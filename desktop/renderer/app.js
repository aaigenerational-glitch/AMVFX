// AMVFX desktop renderer. Talks to the Python sidecar via preload IPC;
// falls back to fetch() when opened in a plain browser for preview.
"use strict";
const $ = (id) => document.getElementById(id);
// Everything interpolated into innerHTML goes through esc(): custom
// preset names, imported settings, extension manifests, Hugging Face
// discovery results and commit messages are all untrusted text.
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
     "'": "&#39;" }[c]));
let state = { settings: {}, presets: [], custom_presets: [],
  custom_preset_settings: {}, extensions: [] };
// Extra relight tools are dirty-tracked: only controls the user
// (or an applied preset) actually changed are sent, so untouched
// defaults -- notably back_intensity 0.8 -- never enable a back
// light or override a preset's fill/rim/ambient/post values.
const relightExtraDirty = new Set();
let relightFillEnabled = true, relightRimEnabled = true,
  relightBackEnabled = false;
// Relight Studio state (v0.253.0): the light rig and overlay stack
// are first-class lists, seeded from the defaults / an applied
// preset and emitted by sliderSettings() as lights[]/overlays[].
// relightLights stays null until first use so seeding can read the
// key-light sliders' current values.
let relightLights = null;
let relightSelectedLight = "key";
let relightSoloLight = "";  // preview-only solo (bundle 16)
let relAnimSelected = "key";
let relAnimLights = {};  // name -> {on, midOn, end, mid}
let relightOverlays = [];
let relightSelectedOverlay = "";
let relightActivePresetId = "";
let relightKnownPasses = null; // null = unknown (badge only)
let relTimeline = null;
let relTimelineSelected = "";
let relTimelineZoom = 1; // 1 = fit; lanes widen, heads stay
let relPreviewsAutoJob = "";
let apiPort = null;
let apiToken = null;
let countdownTimer = null;
let appliedLastJobDir = "";
let customLookNames = [];
// Saving/importing over an existing custom preset/look replaces a
// kept-forever item (case-insensitive, whitespace-cleaned like the
// backend). Confirm by the stored name first, never silently.
function existingCustomName(names, name) {
  const norm = (v) => String(v ?? "").trim().replace(/\s+/g, " ")
    .toLowerCase();
  const target = norm(name);
  if (!target) return null;
  return (names || []).find((n) => norm(n) === target) || null;
}
function confirmReplaceCustom(kind, existing) {
  return confirm(`Replace your existing custom ${kind} ` +
    `“${existing}”? The saved ${kind} will be overwritten — ` +
    "export it first if you want to keep a copy.");
}

// ---- Toasts (bundle 12) ---------------------------------------
// One non-blocking notification system for saves, renders and
// errors, wherever the user currently is: the section status line
// still carries the detail in place, the toast makes sure a
// finished/failed job is noticed from another tab. Errors stay
// longer and announce assertively; identical repeats collapse
// into one toast instead of stacking; hovering or focusing a
// toast pauses its countdown so its action stays clickable.
const TOAST_KINDS = {
  success: { icon: "✓", label: "Done" },
  error: { icon: "✕", label: "Error" },
  warning: { icon: "⚠", label: "Warning" },
  info: { icon: "ℹ", label: "Note" },
};
function normalizeToastKind(kind) {
  return Object.prototype.hasOwnProperty.call(TOAST_KINDS, kind)
    ? kind : "info";
}
function toastDuration(kind, opts) {
  const given = opts && Number(opts.duration);
  if (Number.isFinite(given) && given >= 0) return given;
  return normalizeToastKind(kind) === "error" ? 12000 : 6000;
}
function showToast(message, kind, opts) {
  opts = opts || {};
  const host = $("toast-host");
  const text = String(message || "").trim();
  if (!host || !text) return null;
  kind = normalizeToastKind(kind);
  const key = kind + "\n" + text;
  for (const old of host.querySelectorAll(".toast")) {
    if (old.dataset.toastKey !== key) continue;
    // Same news again: refresh the countdown, note the repeat,
    // never stack a second copy over the first.
    const count = Number(old.dataset.toastCount || 1) + 1;
    old.dataset.toastCount = String(count);
    const badge = old.querySelector(".toast-count");
    if (badge) { badge.hidden = false;
      badge.textContent = "×" + count; }
    if (old._toastRestart) old._toastRestart();
    return old;
  }
  while (host.children.length >= 4) {
    const victim = [...host.children].find(
      (el) => !el.classList.contains("toast-error"))
      || host.firstElementChild;
    if (!victim) break;
    if (victim._toastDismiss) victim._toastDismiss();
    else victim.remove();
  }
  const el = document.createElement("div");
  el.className = "toast toast-" + kind;
  el.dataset.toastKey = key;
  el.dataset.toastCount = "1";
  el.setAttribute("role", kind === "error" ? "alert" : "status");
  el.setAttribute("aria-live",
    kind === "error" ? "assertive" : "polite");
  const icon = document.createElement("span");
  icon.className = "toast-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = TOAST_KINDS[kind].icon;
  const body = document.createElement("span");
  body.className = "toast-msg";
  body.textContent = text;
  const badge = document.createElement("span");
  badge.className = "toast-count";
  badge.hidden = true;
  el.append(icon, body, badge);
  let timer = null;
  const dismiss = () => {
    clearTimeout(timer);
    el.remove();
  };
  el._toastDismiss = dismiss;
  const arm = () => {
    clearTimeout(timer);
    const ms = toastDuration(kind, opts);
    if (ms > 0) timer = setTimeout(dismiss, ms);
  };
  el._toastRestart = arm;
  if (opts.actionLabel && typeof opts.onAction === "function") {
    const action = document.createElement("button");
    action.type = "button";
    action.className = "toast-action";
    action.textContent = opts.actionLabel;
    action.addEventListener("click", () => {
      dismiss();
      opts.onAction();
    });
    el.appendChild(action);
  }
  const close = document.createElement("button");
  close.type = "button";
  close.className = "toast-close";
  close.textContent = "✕";
  close.setAttribute("aria-label",
    "Dismiss notification: " + text);
  close.addEventListener("click", dismiss);
  el.appendChild(close);
  el.addEventListener("mouseenter", () => clearTimeout(timer));
  el.addEventListener("mouseleave", arm);
  el.addEventListener("focusin", () => clearTimeout(timer));
  el.addEventListener("focusout", (e) => {
    if (!el.contains(e.relatedTarget)) arm();
  });
  host.appendChild(el);
  arm();
  return el;
}
// Preview zoom state lives up here: the Relight light-handle
// placement (mid-file) maps through it so handles ride the zoomed
// image; the controllers that mutate it are at the end of file.
const relPreviewZoom = { scale: 1, panX: 0, panY: 0 };
const ccPreviewZoom = { scale: 1, panX: 0, panY: 0 };

async function api(method, route, body) {
  try {
    if (window.amvfx) return await window.amvfx.api(method, route, body);
    const res = await fetch(route, {
      method, headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined });
    return await res.json();
  } catch (e) {
    // Transport failure = engine offline (an engine-side error
    // comes back as {error}, not a throw). Job polling is exempt:
    // runJob retries it and reports lost contact itself.
    if (!String(route).startsWith("/api/job?id=") &&
        typeof showEngineOffline === "function")
      showEngineOffline(e.message);
    throw e;
  }
}
function downloadJson(data, filename) {
  const blob = new Blob([JSON.stringify(data, null, 2)],
                        { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}
const JOB_LABELS = {
  generate: "Generate passes", relight: "Relight render",
  "preset-previews": "Preset previews",
  "ffmpeg-install": "FFmpeg install", "update-apply": "Update",
  "color-render": "Color Correction render",
  "install-profile": "Model profile install",
  "install-model": "Model install",
  "remove-model": "Model removal",
  "prune-model-incomplete": "Incomplete model cleanup",
};
const JOB_BAR_SECTIONS = {
  "gen-progress": "generate", "gen-ffmpeg-progress": "generate",
  "rel-progress": "relight", "cc-progress": "color",
  "models-progress": "models", "upd-progress": "updates",
};
function jobToast(kind, barId, message, toastKind) {
  const section = JOB_BAR_SECTIONS[barId];
  showToast(message, toastKind, section ? {
    actionLabel: "View",
    onAction: () => goto(section),
  } : {});
}
const runningBars = new Set();
async function runJob(kind, body, barId, onProgress) {
  if (runningBars.has(barId))
    throw new Error("already running — wait for it to finish");
  runningBars.add(barId);
  try { return await runJobInner(kind, body, barId, onProgress); }
  finally { runningBars.delete(barId); }
}
async function runJobInner(kind, body, barId, onProgress) {
  const bar = $(barId);
  const fill = bar.querySelector(".progress-fill");
  const stage = bar.querySelector(".progress-stage");
  const pct = bar.querySelector(".progress-pct");
  bar.hidden = false;
  bar.classList.remove("done", "error");
  if (typeof clearJobFailure === "function")
    clearJobFailure(bar);
  // A finished job hides its bar after a delay; if the next job on
  // this bar starts inside that delay, the old timer must not hide
  // the new job's progress (and Cancel button) with it.
  const jobSeq = (bar._jobSeq = (bar._jobSeq || 0) + 1);
  let shownPercent = 0;
  const set = (percent, text) => {
    // Monotonic + clamped in the renderer too: a corrupt/stale
    // percent (NaN, >100, or a stage estimate below the last one)
    // painted the bar backwards or to NaN% width.
    const n = Number(percent);
    if (Number.isFinite(n))
      shownPercent = Math.max(shownPercent,
                              Math.min(100, Math.max(0, Math.round(n))));
    fill.style.width = shownPercent + "%";
    pct.textContent = shownPercent + "%";
    bar.setAttribute("aria-valuenow", String(shownPercent));
    if (text) stage.textContent = text;
    // Batch queue rows mirror the same measured progress.
    if (typeof onProgress === "function")
      onProgress(shownPercent, text || stage.textContent);
  };
  // The previous job's Cancel button (and its closure over the old
  // job id) stayed clickable while this job was starting: clicking
  // it cancelled the OLD job and painted over this one's start.
  const staleCancel = bar.querySelector(".progress-cancel");
  if (staleCancel) { staleCancel.hidden = true;
                     staleCancel.disabled = true;
                     staleCancel.onclick = null; }
  set(2, "Starting…");
  let started;
  const jobLabel = JOB_LABELS[kind] || kind;
  try { started = await api("POST", "/api/job/start", { kind, ...body }); }
  catch (e) { bar.classList.add("error"); set(100, "Failed to start");
    if (typeof showJobFailure === "function")
      showJobFailure(bar, { kind, label: jobLabel,
        outcome: "failed to start", stage: "Starting",
        percent: 100, error: e.message });
    jobToast(kind, barId,
      jobLabel + " failed to start: " + e.message, "error");
    throw e; }
  if (!started || started.error || !started.job_id) {
    bar.classList.add("error");
    const why = (started && started.error) || "job did not start";
    if (typeof showJobFailure === "function")
      showJobFailure(bar, { kind, label: jobLabel,
        outcome: "failed to start", stage: "Starting",
        percent: 100, error: why });
    jobToast(kind, barId,
      jobLabel + " failed to start: " + why, "error");
    throw new Error(why);
  }
  // Cancel button only for kinds the engine can really stop
  // (started.cancellable): generate/relight stop at the next frame
  // checkpoint, preset previews between previews, model installs
  // between checkpoints. Update-apply and model remove/prune must
  // finish, so they get no button instead of a fake one.
  let cancelBtn = bar.querySelector(".progress-cancel");
  if (!cancelBtn) {
    cancelBtn = document.createElement("button");
    cancelBtn.className = "progress-cancel";
    cancelBtn.type = "button";
    bar.appendChild(cancelBtn);
  }
  let cancelling = false;
  cancelBtn.textContent = "Cancel";
  cancelBtn.setAttribute("aria-label", "Cancel " + kind + " job");
  cancelBtn.hidden = !started.cancellable;
  cancelBtn.disabled = false;
  cancelBtn.onclick = async () => {
    cancelBtn.disabled = true;
    cancelBtn.textContent = "Cancelling…";
    set(jobPercent, "Cancelling — stops at the next checkpoint…");
    let r = null;
    try { r = await api("POST", "/api/job/cancel",
                        { id: started.job_id }); }
    catch (e) { /* handled below: never claim a cancel that failed */ }
    if (!r || r.error || !r.cancelling) {
      // The engine refused (already finished / not cancellable) or
      // the request never landed: say so and let the user retry
      // instead of sitting on "Cancelling…" while the job runs on.
      cancelBtn.disabled = false;
      cancelBtn.textContent = "Cancel";
      set(jobPercent, "Cancel not accepted — "
          + ((r && (r.reason || r.error))
             || "could not reach the engine")
          + "; the job is still running");
      return;
    }
    cancelling = true;
  };
  let jobPercent = 2;
  const hideCancel = () => { cancelBtn.hidden = true; };
  let pollFails = 0;
  for (;;) {
    await new Promise((r) => setTimeout(r, 350));
    let job;
    try { job = await api("GET", "/api/job?id=" + started.job_id); pollFails = 0; }
    catch (e) {
      if (++pollFails >= 20) { hideCancel(); bar.classList.add("error");
        if (typeof showEngineOffline === "function")
          showEngineOffline("lost contact during " + jobLabel);
        if (typeof showJobFailure === "function")
          showJobFailure(bar, { kind, label: jobLabel,
            outcome: "lost contact", jobId: started.job_id,
            stage: stage.textContent, percent: jobPercent,
            error: "lost contact with the AMVFX engine" });
        jobToast(kind, barId, jobLabel +
          " — lost contact with the AMVFX engine", "error");
        throw new Error("lost contact with the AMVFX engine"); }
      continue;
    }
    if (job.error && !job.status) { hideCancel(); bar.classList.add("error");
      if (typeof showJobFailure === "function")
        showJobFailure(bar, { kind, label: jobLabel,
          outcome: "failed", jobId: started.job_id,
          stage: stage.textContent, percent: jobPercent,
          error: job.error });
      jobToast(kind, barId, jobLabel + " failed: " + job.error,
        "error");
      throw new Error(job.error); }
    jobPercent = job.percent;
    // Keep the cancelling state visible: the poll used to paint the
    // job's own stage over "Cancelling…" within 350 ms.
    if (job.cancel_requested) cancelling = true;
    set(job.percent, cancelling && job.status === "running"
        ? "Cancelling — " + (job.stage || "stopping…") : job.stage);
    if (job.status === "cancelled") {
      hideCancel();
      bar.classList.add("error");
      set(job.percent, job.stage || "Cancelled");
      if (typeof showJobFailure === "function")
        showJobFailure(bar, { kind, label: jobLabel,
          outcome: "cancelled", jobId: started.job_id,
          stage: job.stage, percent: job.percent,
          error: job.error || job.stage || "cancelled" });
      jobToast(kind, barId, jobLabel + " cancelled", "warning");
      throw new Error(job.stage || job.error || "cancelled");
    }
    if (job.status === "done") {
      hideCancel();
      bar.classList.add("done"); set(100, "Done");
      jobToast(kind, barId, jobLabel + " finished", "success");
      setTimeout(() => { if (bar._jobSeq === jobSeq) bar.hidden = true; }, 1600);
      return job.result;
    }
    if (job.status === "error") {
      hideCancel();
      bar.classList.add("error");
      set(job.percent, "Error: " + (job.error || "job failed"));
      if (typeof showJobFailure === "function")
        showJobFailure(bar, { kind, label: jobLabel,
          outcome: "failed", jobId: started.job_id,
          stage: job.stage, percent: job.percent,
          error: job.error || "job failed" });
      jobToast(kind, barId, jobLabel + " failed: " +
        (job.error || "job failed"), "error");
      throw new Error(job.error || "job failed");
    }
  }
}
async function fileUrl(path) {
  if (!apiPort && window.amvfx) apiPort = await window.amvfx.apiPort();
  if (!apiToken && window.amvfx && window.amvfx.apiToken)
    apiToken = await window.amvfx.apiToken();
  const base = apiPort ? `http://127.0.0.1:${apiPort}` : "";
  // Media elements cannot set headers, so /file carries the session
  // token as a query parameter (the engine accepts it only there).
  const tok = apiToken ? `&token=${encodeURIComponent(apiToken)}` : "";
  return `${base}/file?path=${encodeURIComponent(path)}${tok}`;
}

// Section -> preview player, filled in once both players exist
// (goto can run at startup, before the Player class is defined).
let sectionPlayers = null;
// Bundle 23 state lives here because goto()/the players run
// before the bundle-23 block at the end of this file; the
// functions there are hoisted, this object is the shared state.
const bundle23 = { ready: false, ccPlaying: false,
  ccPlayTimer: null, ccPreviewTimer: null, ccInfo: null,
  ccInfoToken: 0, syncing: false, suppressRelightRender: false,
  relightSyncDirty: false, recentSignature: "",
  dragDepth: 0 };
// Bundle 24 state (proxy preview quality, render work area,
// CC split two grades, Relight light gizmo): shared here
// because liveRelight / runCcPreview / ccApplyCompare run
// before the bundle-24 block at the end of this file.
const bundle24 = { ready: false,
  workArea: { job: "", use: false, start: 0, end: 0 },
  gradeB: null, gradeBKey: "", gradeBInFlight: false,
  gradeBQueued: false, gizmoDrag: null };
function pauseOffscreenPlayers(activeSection, reason) {
  if (!sectionPlayers) return;
  for (const [section, player] of Object.entries(sectionPlayers)) {
    if (section === activeSection || !player.playing) continue;
    if (activeSection && sectionPlayers[activeSection] === player)
      continue;
    player.pause();
    const status = $(player.pre + "-status");
    if (status) status.textContent =
      "Preview paused (" + reason + ") — your place is kept; " +
      "press Play to resume.";
  }
}
const WS_MODES = ["generate", "relight", "stage", "color",
                  "export"];
function goto(section) {
  // Unified Workspace: old studio sections are modes, not rooms.
  if (WS_MODES.includes(section) || section === "timeline") {
    if (typeof setWorkspaceMode === "function" &&
        section !== "timeline") setWorkspaceMode(section);
    section = "workspace";
  }
  const navSection = (section === "latest" ||
    section === "archive") ? "updates" : section;
  document.body.dataset.section = section;
  document.querySelectorAll("#nav-items button").forEach((b) => {
    const on = b.dataset.section === navSection;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".section").forEach((s) =>
    s.classList.toggle("active", s.id === "section-" + section));
  // The hero loop is motion nobody is watching off Home: pause the
  // video there (the particle canvas checks the same condition).
  if (typeof syncHeroVideo === "function") syncHeroVideo();
  // Same for the preview players, with higher stakes: leaving
  // Relight while it played kept stepping frames and firing a
  // live-relight engine render per frame indefinitely (Loop is
  // on by default), competing with whatever the user went to do;
  // a Generate video kept its audio playing in a section where
  // Space no longer targets it. Pause, keep the place, say so.
  pauseOffscreenPlayers(section, "you left this section");
  // Color Correction playback renders a graded frame per step
  // through the engine: leaving the section pauses it too.
  if (section !== "color" &&
      typeof ccPausePlayback === "function")
    ccPausePlayback("you left this section");
  // A frame synced from Color Correction moved the Relight
  // playhead without rendering the relight (the engine was
  // busy grading); entering Relight renders it now.
  if (section === "relight" && bundle23.relightSyncDirty &&
      typeof liveRelight === "function") {
    bundle23.relightSyncDirty = false;
    liveRelight();
  }
  if (section === "color" &&
      typeof refreshCcJobInfo === "function")
    refreshCcJobInfo();
  if (section === "workspace" &&
      typeof enterTimelineWorkspace === "function")
    enterTimelineWorkspace();
  if (typeof syncJobContext === "function") syncJobContext();
  if (typeof noteSection === "function") noteSection(section);
}
document.querySelectorAll("#nav-items button").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.section)));
document.querySelectorAll("[data-goto]").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.goto)));

// ---- Bundle 13: workspace layouts, onboarding tour, error
// recovery ---------------------------------------------------
// Layout state (last section, panel collapse, tour done, CC
// draft) lives in settings.json via /api/settings, so it
// survives restarts, updates and reinstalls like every other
// preference -- and exports/imports with the settings file.
let workspaceReady = false;   // first status applied
let workspaceRestoring = false;
let panelSaveTimer = null;
let panelSavePending = {};
const panelDefaults = {};     // key -> open as first built
let lastSectionSaveTimer = null;
let lastSectionSaved = "";

function panelSlug(text) {
  return String(text || "").toLowerCase()
    .replace(/\([^)]*\)\s*$/, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")
    .replace(/-\d+$/, "").slice(0, 80);
}
function panelKeyFor(el) {
  if (!el || el.tagName !== "DETAILS") return "";
  // Job failure expanders are transient diagnostics, not layout.
  if (el.classList.contains("job-failure")) return "";
  if (el.id) return "id:" + el.id;
  const d = el.dataset || {};
  const named = (d.relStagePanel ? d.relStagePanel + "-" : "") +
    (d.relGroup || d.lookGroup || d.stageToolGroup ||
     d.foGroup || "");
  const section = el.closest(".section");
  const where = section ? section.id.replace("section-", "") : "app";
  const summary = el.querySelector(":scope > summary");
  const label = named || (summary ? summary.textContent : "");
  const cls = (el.className || "panel").split(/\s+/)[0];
  return where + ":" + cls + ":" + panelSlug(label);
}
function panelStatesNow() {
  return (state.settings && state.settings.panel_states) || {};
}
function panelOpenSaved(el, fallback) {
  const key = panelKeyFor(el);
  const saved = panelStatesNow();
  return key && Object.prototype.hasOwnProperty.call(saved, key)
    ? !!saved[key] : fallback;
}
function restorePanelStates(root) {
  const scope = root || document;
  const panels = scope.querySelectorAll
    ? [...scope.querySelectorAll("details")] : [];
  if (scope.tagName === "DETAILS") panels.unshift(scope);
  workspaceRestoring = true;
  try {
    for (const el of panels) {
      const key = panelKeyFor(el);
      if (!key) continue;
      if (!(key in panelDefaults)) panelDefaults[key] = el.open;
      const saved = panelStatesNow();
      if (Object.prototype.hasOwnProperty.call(saved, key))
        el.open = !!saved[key];
    }
  } finally { workspaceRestoring = false; }
}
function queuePanelSave(key, open) {
  if (!workspaceReady || !key) return;
  panelSavePending[key] = !!open;
  if (!state.settings.panel_states)
    state.settings.panel_states = {};
  state.settings.panel_states[key] = !!open;
  clearTimeout(panelSaveTimer);
  panelSaveTimer = setTimeout(() => {
    const patch = { panel_states: { ...panelSavePending } };
    panelSavePending = {};
    saveSettings(patch).catch((e) => showToast(
      "Workspace layout could not be saved: " + e.message,
      "warning"));
  }, 400);
}
// Only a real summary activation is layout intent. Search
// filters, palette jumps and format-option sync all open/close
// groups programmatically; saving those would let a search
// overwrite the layout the user chose.
let panelToggleIntent = null;
document.addEventListener("click", (e) => {
  const summary = e.target.closest
    ? e.target.closest("summary") : null;
  const details = summary && summary.parentElement;
  if (details && details.tagName === "DETAILS")
    panelToggleIntent = { key: panelKeyFor(details),
                          at: Date.now() };
}, true);
document.addEventListener("toggle", (e) => {
  const el = e.target;
  if (workspaceRestoring || !el || el.tagName !== "DETAILS")
    return;
  const key = panelKeyFor(el);
  if (panelToggleIntent && panelToggleIntent.key === key &&
      Date.now() - panelToggleIntent.at < 1500) {
    panelToggleIntent = null;
    queuePanelSave(key, el.open);
  }
}, true);
function noteSection(section) {
  if (!workspaceReady || workspaceRestoring || !section ||
      section === lastSectionSaved) return;
  lastSectionSaved = section;
  if (state.settings) state.settings.last_section = section;
  clearTimeout(lastSectionSaveTimer);
  lastSectionSaveTimer = setTimeout(() => {
    saveSettings({ last_section: section }).catch(() => {});
  }, 400);
}
function restoreWorkspace(s, forceAll) {
  // Only first apply / import restores wholesale: re-applying on
  // every save would close groups a search or palette jump just
  // opened. Dynamic renders restore their own panels.
  if (!forceAll) return;
  restorePanelStates(document);
  const first = !workspaceReady;
  workspaceReady = true;
  lastSectionSaved = s.last_section || "home";
  // A recovered CC draft is offered, never silently applied over
  // whatever chain the user builds first.
  offerNextCcDraft(s);
  if (typeof applyCcViewPrefs === "function")
    applyCcViewPrefs(s);
  if (typeof applyStudioLayout === "function")
    applyStudioLayout(s.studio_layout || {});
  if (first && s.last_section && s.last_section !== "home" &&
      document.getElementById("section-" + s.last_section)) {
    workspaceRestoring = true;
    try { goto(s.last_section); }
    finally { workspaceRestoring = false; }
  }
  if (first) maybeStartTour(s);
}
async function resetWorkspaceLayout() {
  const status = $("workspace-status");
  try {
    await saveSettings({ panel_states: {}, studio_layout: {},
                         last_section: "home" });
  } catch (e) {
    if (status) status.textContent =
      "Reset failed: " + e.message;
    return;
  }
  if (state.settings) {
    state.settings.panel_states = {};
    state.settings.studio_layout = {};
    state.settings.last_section = "home";
  }
  if (typeof applyStudioLayout === "function")
    applyStudioLayout({});
  if (typeof setStudioFocus === "function") {
    setStudioFocus("cc", false);
    setStudioFocus("rel", false);
  }
  lastSectionSaved = "home";
  workspaceRestoring = true;
  try {
    document.querySelectorAll("details").forEach((el) => {
      const key = panelKeyFor(el);
      if (key in panelDefaults) el.open = panelDefaults[key];
    });
    goto("home");
  } finally { workspaceRestoring = false; }
  if (status) status.textContent =
    "Workspace layout reset — panels and studio column widths " +
    "back to their defaults, guides off, Home is the start " +
    "section. Your Color Correction draft, " +
    "presets and settings were kept.";
  showToast("Workspace layout reset", "success");
}

// ---- Onboarding tour -----------------------------------------
// First run only: a returning user (job history or a last job
// folder) is marked done silently instead of being toured on
// upgrade. Replay any time from Customize / the palette.
const TOUR_STEPS = [
  { section: "generate", title: "1 · Generate passes",
    text: "Start here: pick a clip or image and AMVFX renders " +
      "its VFX passes — alpha, depth, normals, base color and " +
      "more — into a job folder on your machine." },
  { section: "relight", title: "2 · Anime Relight",
    text: "Open that job folder here and light the character " +
      "with every pass at once: point, spot and rim lights, " +
      "cel bands, shadows and glow, previewed live." },
  { section: "color", title: "3 · Color Correction",
    text: "Grade the result as a layer chain — 62 compound " +
      "effects, looks, scopes and before/after. Your chain " +
      "autosaves as a named draft, so a restart never loses it." },
  { section: "stage", title: "4 · Stage & Looks",
    text: "Composite the character onto a background plate " +
      "with a matched shadow and rim light, then finish with " +
      "a look. That is the whole pipeline — Generate, Relight, " +
      "grade, stage." },
];
let tourStep = -1;
let tourReturnFocus = null;
function tourShouldRun(s, status) {
  if (!s || s.onboarding_done) return false;
  const history = status && Array.isArray(status.history)
    ? status.history : [];
  return history.length === 0 && !s.last_job_dir;
}
function maybeStartTour(s) {
  if (s.onboarding_done) return;
  if (!tourShouldRun(s, state)) {
    // Existing user meeting the tour key for the first time:
    // record done, never interrupt them with a first-run tour.
    saveSettings({ onboarding_done: true }).catch(() => {});
    if (state.settings) state.settings.onboarding_done = true;
    return;
  }
  startTour();
}
function clearTourHighlight() {
  document.querySelectorAll(".tour-highlight").forEach((el) =>
    el.classList.remove("tour-highlight"));
}
function showTourStep(index) {
  tourStep = Math.max(0, Math.min(TOUR_STEPS.length - 1, index));
  const step = TOUR_STEPS[tourStep];
  goto(step.section);
  clearTourHighlight();
  const nav = document.querySelector(
    `#nav-items button[data-section="${step.section}"]`);
  if (nav) nav.classList.add("tour-highlight");
  const head = document.querySelector(
    "#section-" + step.section + " h2");
  if (head) head.classList.add("tour-highlight");
  $("tour-progress").textContent =
    `Step ${tourStep + 1} of ${TOUR_STEPS.length}`;
  $("tour-title").textContent = step.title;
  $("tour-text").textContent = step.text;
  $("tour-back").disabled = tourStep === 0;
  $("tour-next").textContent =
    tourStep === TOUR_STEPS.length - 1 ? "Finish" : "Next";
  $("tour-card").hidden = false;
  $("tour-next").focus();
}
function startTour() {
  if (tourStep >= 0 && !$("tour-card").hidden) return;
  tourReturnFocus = document.activeElement;
  showTourStep(0);
}
function endTour(finished) {
  if (tourStep < 0) return;
  tourStep = -1;
  $("tour-card").hidden = true;
  clearTourHighlight();
  if (state.settings) state.settings.onboarding_done = true;
  saveSettings({ onboarding_done: true }).catch((e) =>
    showToast("Tour choice could not be saved: " + e.message,
      "warning"));
  showToast(finished
    ? "Tour finished — replay it any time from Customize"
    : "Tour skipped — replay it any time from Customize",
    "info");
  const backSection = tourReturnFocus && tourReturnFocus.closest
    ? tourReturnFocus.closest(".section") : null;
  if (tourReturnFocus && document.contains(tourReturnFocus) &&
      tourReturnFocus.focus &&
      (!backSection || backSection.classList.contains("active")))
    tourReturnFocus.focus();
  tourReturnFocus = null;
}
$("tour-next").addEventListener("click", () => {
  if (tourStep >= TOUR_STEPS.length - 1) endTour(true);
  else showTourStep(tourStep + 1);
});
$("tour-back").addEventListener("click", () =>
  showTourStep(tourStep - 1));
$("tour-skip").addEventListener("click", () => endTour(false));
document.addEventListener("keydown", (e) => {
  if (tourStep >= 0 && e.key === "Escape" &&
      $("palette-overlay").hidden &&
      $("shortcuts-overlay").hidden) {
    e.preventDefault();
    endTour(false);
  }
});

// ---- Error recovery: engine banner + diagnostics -------------
let engineOfflineMessage = "";
let engineBannerDismissedFor = "";
function diagnosticsText(title, lines) {
  const rows = ["AMVFX diagnostics — " + title,
    "Version: " + ((state && state.version) || "unknown"),
    "When: " + new Date().toISOString(),
    "Section: " + (document.querySelector(".section.active")
      ? document.querySelector(".section.active").id
          .replace("section-", "") : "unknown")];
  for (const [k, v] of lines || [])
    if (v !== undefined && v !== null && String(v) !== "")
      rows.push(k + ": " + v);
  rows.push("Review before sharing — error text can contain " +
    "file paths from this machine.");
  return rows.join("\n");
}
async function copyDiagnostics(text, what) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText)
      await navigator.clipboard.writeText(text);
    else {
      const box = document.createElement("textarea");
      box.value = text;
      box.setAttribute("readonly", "");
      box.style.position = "fixed";
      box.style.opacity = "0";
      document.body.appendChild(box);
      box.select();
      const ok = document.execCommand &&
        document.execCommand("copy");
      box.remove();
      if (!ok) throw new Error("clipboard unavailable");
    }
    showToast((what || "Diagnostics") + " copied — review it " +
      "before sharing (it can contain file paths)", "success");
    return true;
  } catch (e) {
    showToast("Copy failed: " + e.message +
      " — the details stay on screen to copy by hand", "error");
    return false;
  }
}
function showEngineOffline(message) {
  const banner = $("engine-banner");
  if (!banner) return;
  engineOfflineMessage = String(message || "not responding");
  if (engineBannerDismissedFor === engineOfflineMessage &&
      banner.hidden) return;
  $("engine-banner-text").textContent =
    "The local engine is not responding (" +
    engineOfflineMessage + "). Jobs and saves cannot run " +
    "until it answers.";
  const restart = $("engine-restart");
  if (restart) {
    const can = !!(window.amvfx && window.amvfx.relaunch);
    restart.hidden = !can;
    restart.disabled = false;
    restart.textContent = "Restart AMVFX";
  }
  banner.hidden = false;
}
function hideEngineOffline() {
  const banner = $("engine-banner");
  if (banner) banner.hidden = true;
  engineOfflineMessage = "";
  engineBannerDismissedFor = "";
}
$("engine-banner-dismiss").addEventListener("click", () => {
  engineBannerDismissedFor = engineOfflineMessage;
  $("engine-banner").hidden = true;
});
$("engine-retry").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "Retrying…";
  try {
    await refreshStatus();
    hideEngineOffline();
    showToast("Engine is back — connection restored", "success");
  } catch (err) {
    showEngineOffline(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Retry connection";
  }
});
$("engine-restart").addEventListener("click", async (e) => {
  if (!window.amvfx || !window.amvfx.relaunch) return;
  if (!confirm("Restart AMVFX now? A running job will stop. " +
      "Settings, presets, models and your Color Correction " +
      "draft are kept.")) return;
  e.currentTarget.disabled = true;
  e.currentTarget.textContent = "Restarting…";
  try { await window.amvfx.relaunch(); }
  catch (err) {
    e.currentTarget.disabled = false;
    e.currentTarget.textContent = "Restart AMVFX";
    showToast("Restart failed: " + err.message, "error");
  }
});
$("engine-copy-diagnostics").addEventListener("click", () =>
  copyDiagnostics(diagnosticsText("engine offline", [
    ["Error", engineOfflineMessage],
    ["Last status refresh", lastStatusRefreshAt || "never"],
  ]), "Engine diagnostics"));

// Job failure detail: the progress bar keeps an expander with
// everything known about the failure and a copy button, instead
// of one truncated stage line.
function jobFailureText(info) {
  return diagnosticsText(info.label + " " + info.outcome, [
    ["Job kind", info.kind],
    ["Job id", info.jobId],
    ["Stage", info.stage],
    ["Progress", info.percent === undefined ? ""
      : info.percent + "%"],
    ["Error", info.error],
  ]);
}
function showJobFailure(bar, info) {
  if (!bar) return;
  bar.querySelectorAll(".job-failure").forEach((el) => el.remove());
  const box = document.createElement("details");
  box.className = "job-failure";
  const summary = document.createElement("summary");
  summary.textContent = info.outcome === "cancelled"
    ? "Cancelled — details" : "Failure details";
  const pre = document.createElement("pre");
  pre.className = "job-failure-text";
  pre.textContent = jobFailureText(info);
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "job-failure-copy";
  copy.textContent = "Copy diagnostics";
  copy.addEventListener("click", () =>
    copyDiagnostics(pre.textContent, "Job diagnostics"));
  box.append(summary, pre, copy);
  bar.appendChild(box);
  bar.hidden = false;
}
function clearJobFailure(bar) {
  if (bar) bar.querySelectorAll(".job-failure")
    .forEach((el) => el.remove());
}

// ---- Color Correction draft autosave / recovery --------------
// Every chain edit funnels through scheduleCcPreview, so the
// draft hooks there: debounced, named, and paused while a
// recovered draft is still awaiting the user's choice.
let ccDraftTimer = null;
let ccDraftSignature = "";
let ccDraftPending = null;   // recovered draft awaiting choice
let ccDraftPendingSource = "cc_draft";  // or "parked" (kept for later)
function ccDraftName(job, stack, when) {
  const base = String(job || "").replace(/[\\/]+$/, "")
    .split(/[\\/]/).pop();
  const stamp = (when || new Date()).toISOString()
    .slice(0, 16).replace("T", " ");
  return "Autosave — " + (base || "Untitled chain") + " — " +
    stack.length + " layer(s) — " + stamp;
}
function ccDraftStatus(msg) {
  const el = $("cc-draft-status");
  if (el) el.textContent = msg;
}
function ccDraftValid(draft) {
  return !!(draft && Array.isArray(draft.stack) &&
            draft.stack.length);
}
function ccParkedDrafts(settings) {
  const v = (settings || (state && state.settings) || {})
    .cc_draft_parked;
  return Array.isArray(v) ? v.filter(ccDraftValid) : [];
}
function queueCcDraftAutosave() {
  // Only an unresolved recovered draft pauses autosave (it is
  // the live cc_draft slot). A parked draft lives in its own
  // slot, so the current chain keeps autosaving beside it --
  // declining to restore right now must not leave new work
  // unprotected until the user discards the old chain.
  if (!workspaceReady || (ccDraftPending &&
      ccDraftPendingSource === "cc_draft")) return;
  clearTimeout(ccDraftTimer);
  ccDraftTimer = setTimeout(saveCcDraft, 800);
}
async function saveCcDraft() {
  if (!workspaceReady || (ccDraftPending &&
      ccDraftPendingSource === "cc_draft")) return;
  const stack = ccSerializeStack();
  const job = ccJob();
  const signature = JSON.stringify(
    { job, frame: ccFrame(), stack });
  if (signature === ccDraftSignature) return;
  if (!stack.length) {
    // An emptied chain clears the draft -- recovering a chain
    // the user deliberately cleared would be a haunting.
    if (!state.settings.cc_draft ||
        !Object.keys(state.settings.cc_draft).length) {
      ccDraftSignature = signature;
      return;
    }
    try {
      await saveSettings({ cc_draft: {} });
      ccDraftSignature = signature;
      ccDraftStatus("Chain cleared — autosave draft removed.");
    } catch (e) {
      ccDraftStatus("Draft could not be cleared: " + e.message);
    }
    return;
  }
  const draft = { name: ccDraftName(job, stack), job_dir: job,
    frame: ccFrame(), saved_at: new Date().toISOString(),
    stack };
  try {
    await saveSettings({ cc_draft: draft });
    ccDraftSignature = signature;
    if (state.settings) state.settings.cc_draft = draft;
    ccDraftStatus("Draft autosaved: " + draft.name +
      " — recover it here after a restart.");
  } catch (e) {
    ccDraftStatus("Draft autosave failed: " + e.message +
      " — save the stack to the job folder to keep this chain.");
  }
}
function offerCcDraft(draft, source) {
  const banner = $("cc-draft-banner");
  if (!banner) return false;
  if (!ccDraftValid(draft)) {
    banner.hidden = true;
    ccDraftPending = null;
    return false;
  }
  ccDraftPending = draft;
  ccDraftPendingSource = source === "parked" ? "parked"
                                             : "cc_draft";
  $("cc-draft-name").textContent =
    (draft.name || "Autosave draft") +
    (draft.job_dir ? " · job " + draft.job_dir : "") +
    " · frame " + (draft.frame || 0) + ".";
  const hint = $("cc-draft-hint");
  if (hint) hint.textContent =
    ccDraftPendingSource === "parked"
      ? "Kept for later earlier — autosave of your current " +
        "chain keeps running beside it. Restore swaps it in; " +
        "the current autosave is parked in its place."
      : "Autosave is paused until you choose, so this draft " +
        "cannot be overwritten. Keep for later parks it and " +
        "autosave resumes for your current chain.";
  banner.hidden = false;
  ccDraftStatus("An autosaved chain from before the restart " +
    "is waiting above — Restore, Keep for later, or Discard it.");
  return true;
}
function offerParkedCcDraft(settings) {
  const parked = ccParkedDrafts(settings);
  if (parked.length) return offerCcDraft(parked[0], "parked");
  $("cc-draft-banner").hidden = true;
  ccDraftPending = null;
  return false;
}
function offerNextCcDraft(settings) {
  const s = settings || (state && state.settings) || {};
  if (ccDraftValid(s.cc_draft))
    return offerCcDraft(s.cc_draft, "cc_draft");
  return offerParkedCcDraft(s);
}
async function parkCcDraft() {
  const draft = ccDraftPending;
  if (!draft) return;
  if (ccDraftPendingSource === "parked") {
    // Already parked: just put the banner away. It is offered
    // again next restart; autosave never paused for it.
    ccDraftPending = null;
    $("cc-draft-banner").hidden = true;
    ccDraftStatus("Draft kept for later — it will be offered " +
      "again next restart, and autosave keeps running.");
    return;
  }
  const parked = ccParkedDrafts();
  if (parked.length >= 4) {
    ccDraftStatus("Four drafts are already kept for later — " +
      "Restore or Discard this one first, then resolve a kept " +
      "draft before parking another.");
    return;
  }
  ccDraftPending = null;
  $("cc-draft-banner").hidden = true;
  try {
    await saveSettings({ cc_draft: {},
      cc_draft_parked: [...parked, draft] });
    ccDraftSignature = "";
    ccDraftStatus("Draft kept for later" +
      (draft.name ? " \u201c" + draft.name + "\u201d" : "") +
      " — autosave resumes for your current chain, and the " +
      "kept draft is offered again next restart.");
    queueCcDraftAutosave();
  } catch (e) {
    ccDraftPending = draft;
    ccDraftPendingSource = "cc_draft";
    $("cc-draft-banner").hidden = false;
    ccDraftStatus("Keep for later failed: " + e.message +
      " — the draft is still saved and autosave stays paused.");
  }
}
async function restoreCcDraft() {
  const draft = ccDraftPending;
  if (!draft) return;
  const ok = await loadCcRegistry();
  if (!ok || !ccRegistry.length) {
    ccDraftStatus("Effects registry did not load, so the " +
      "draft cannot be restored yet — it is kept; retry when " +
      "the engine answers.");
    return;
  }
  const source = ccDraftPendingSource;
  let keptAfter = ccParkedDrafts().length;
  if (source === "parked") {
    // Swap, never overwrite: the current chain's autosave takes
    // the parked slot this draft vacates.
    const remaining = ccParkedDrafts()
      .filter((d) => d !== draft);
    const current = state.settings && state.settings.cc_draft;
    if (ccDraftValid(current)) remaining.push(current);
    keptAfter = remaining.length;
    saveSettings({ cc_draft_parked: remaining }).catch((e) =>
      ccDraftStatus("Restored, but parking the previous " +
        "autosave failed: " + e.message));
  }
  if (draft.job_dir) {
    $("cc-job").value = draft.job_dir;
    $("rel-job").value = draft.job_dir;
  }
  $("cc-frame").value = draft.frame || 0;
  ccDraftPending = null;
  $("cc-draft-banner").hidden = true;
  ccApplyStackEntries(ccClone(draft.stack),
    "recovered draft \u201c" + (draft.name || "Autosave") + "\u201d",
    false);
  ccDraftSignature = "";
  queueCcDraftAutosave();
  goto("color");
  showToast("Recovered draft: " + (draft.name || "Autosave"),
    "success");
  if (keptAfter) ccDraftStatus(keptAfter +
    " kept draft(s) still parked " +
    "— offered again next restart.");
}
async function discardCcDraft() {
  const draft = ccDraftPending;
  if (!draft) return;
  // The draft may be the only copy of that chain: one misclick
  // used to destroy it with no confirm (every other delete in
  // the app confirms by name).
  if (!confirm("Discard autosaved draft \u201c" +
      (draft.name || "Autosave") + "\u201d? This deletes the " +
      "only autosaved copy of that chain; a stack saved to the " +
      "job folder or as a preset is untouched.")) {
    ccDraftStatus("Draft kept — Restore or Keep for later " +
      "when you are ready.");
    return;
  }
  const source = ccDraftPendingSource;
  ccDraftPending = null;
  $("cc-draft-banner").hidden = true;
  try {
    await saveSettings(source === "parked"
      ? { cc_draft_parked: ccParkedDrafts()
            .filter((d) => d !== draft) }
      : { cc_draft: {} });
    ccDraftSignature = "";
    ccDraftStatus("Discarded draft" +
      (draft.name ? " \u201c" + draft.name + "\u201d" : "") +
      " — autosave resumes with your next chain edit.");
    queueCcDraftAutosave();
    offerParkedCcDraft();
  } catch (e) {
    ccDraftPending = draft;
    ccDraftPendingSource = source;
    $("cc-draft-banner").hidden = false;
    ccDraftStatus("Discard failed: " + e.message +
      " — the draft is still saved.");
  }
}
$("cc-draft-restore").addEventListener("click", restoreCcDraft);
$("cc-draft-park").addEventListener("click", parkCcDraft);
$("cc-draft-discard").addEventListener("click", discardCcDraft);
$("tour-replay").addEventListener("click", () => startTour());
$("workspace-reset").addEventListener("click",
  resetWorkspaceLayout);



// Text sitting ON the accent gradient (primary buttons, active nav)
// was hardcoded white: on the mono theme (accent #f4f1ff) that is
// 1.11:1 contrast -- invisible -- and neon/sakura/forest/sunset all
// sat under 2.7:1. Pick ink or white by WCAG relative luminance,
// judged on the WORSE of the two gradient stops, so any theme or
// custom accent pair keeps its label readable. Pure + node-tested.
function _relLuminance(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!m) return null;
  const n = parseInt(m[1], 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}
function onAccentColor(accent, accent2) {
  const stops = [accent, accent2].map(_relLuminance)
    .filter((v) => v !== null);
  if (!stops.length) return "#ffffff";
  const worst = (fg) => Math.min(...stops.map((bg) =>
    (Math.max(fg, bg) + 0.05) / (Math.min(fg, bg) + 0.05)));
  // ink #0b0b12 luminance ~= 0.0037; white = 1
  return worst(0.0037) >= worst(1) ? "#0b0b12" : "#ffffff";
}

// Accent as TEXT (slider values, modified dots) failed WCAG on
// several themes: default gel pink is 3.7-4.3:1 on the lighter
// panel2 surfaces and the violet swatch ~2.5:1 everywhere.
// Lighten the accent toward white until it clears 4.5:1 against
// every theme's panel2 surface (sakura #381c40 / sunset
// #3d1e2b are the worst cases) so --accent-text is safe on
// every theme + custom accent. Pure + node-tested.
function accentTextColor(accent) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(accent || ""));
  if (!m) return "#f4f1ff";
  let rgb = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16));
  const hex = (c) => "#" + c.map((v) =>
    Math.round(v).toString(16).padStart(2, "0")).join("");
  const ratio = (fg, bg) => {
    const a = _relLuminance(fg), b = _relLuminance(bg);
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  };
  const panels = ["#1b1b38", "#381c40", "#101d45", "#242424",
                  "#3d1e2b", "#1a3428"];
  for (let i = 0; i < 40 &&
       Math.min(...panels.map((p) => ratio(hex(rgb), p))) < 4.5;
       i++)
    rgb = rgb.map((v) => v + (255 - v) * 0.12);
  return hex(rgb);
}
const THEME_ACCENTS = {
  midnight: ["#ff2e63", "#08d9d6"], sakura: ["#ff7eb6", "#ffd166"],
  neon: ["#00e5ff", "#ff2e63"], mono: ["#f4f1ff", "#8a8a8a"],
  sunset: ["#ff7b00", "#ff2e63"], forest: ["#2ee66b", "#08d9d6"],
};
// Theme background per theme, mirroring styles.css --bg (a test
// pins the two equal). The <meta name="theme-color"> chrome tint
// was hardcoded midnight, so every other theme kept a midnight
// title/address bar around a differently-coloured app; MDN: the
// UA re-reads theme-color when its content attribute changes.
const THEME_BG = {
  midnight: "#0b0b14", sakura: "#1d0f1e", neon: "#050a18",
  mono: "#101010", sunset: "#1c0f14", forest: "#0a1712",
};
function themeBgColor(theme) {
  return THEME_BG[theme] || THEME_BG.midnight;
}
// Pure helpers (node-tested): which element a hero path belongs in,
// and frame-rate-independent particle motion. The file picker offers
// mkv/m4v clips, but the old regex sent them to <img> (broken icon);
// unknown types get no element instead of a broken one.
function heroMediaKind(path) {
  const ext = String(path || "").split("?")[0].split(".").pop()
    .toLowerCase();
  if (["mp4", "webm", "mov", "m4v", "mkv"].includes(ext)) return "video";
  if (["png", "jpg", "jpeg", "gif", "webp", "bmp", "avif"]
      .includes(ext))
    return "image";
  return "";
}
// Animated-image heroes (GIF / animated WebP / AVIF) have no pause
// API and CSS cannot stop them: under animations-off / reduced
// motion the hero must be frozen to a still frame (canvas) or not
// shown animated at all.
function heroAnimatedImage(path) {
  const ext = String(path || "").split("?")[0].split(".").pop()
    .toLowerCase();
  return ["gif", "webp", "avif"].includes(ext);
}
function hexToRgbTriplet(hex, fallback) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || "").trim());
  if (!m) return fallback;
  const n = parseInt(m[1], 16);
  return `${(n >> 16) & 255},${(n >> 8) & 255},${n & 255}`;
}
// Advance one particle by dt seconds (speeds are px/second, so a
// 120 Hz display no longer runs the loop twice as fast as 60 Hz).
function particleAdvance(p, dt, width, height) {
  p.y -= p.s * dt;
  p.x += Math.sin(p.y / 40) * 24 * dt;
  if (p.y < -4) { p.y = height + 4; p.wrapped = true; }
  if (p.x < -4) p.x = width + 4;
  if (p.x > width + 4) p.x = -4;
  return p;
}
// Backing-store size for the hero canvas: CSS size x devicePixelRatio
// (capped at 2 -- beyond that the particle blur is invisible and the
// bitmap quadruples for nothing). Without this the canvas bitmap was
// CSS-sized, so on a 150%/200% scaled display (most Windows laptops,
// every Retina Mac) the browser upscaled it and the hero particles
// rendered as soft blobs instead of the crisp dots drawn. Pure +
// node-tested; drawing stays in CSS pixels via setTransform.
function heroCanvasSize(cssW, cssH, dpr) {
  const scale = Math.min(Math.max(Number(dpr) || 1, 1), 2);
  return { width: Math.round(cssW * scale),
           height: Math.round(cssH * scale), scale };
}
const reducedMotionQuery =
  matchMedia("(prefers-reduced-motion: reduce)");
function motionReduced(s) {
  if (!s.animations) return true;
  if (s.motion === "reduced") return true;
  if (s.motion === "full") return false;
  return reducedMotionQuery.matches; // "system" (default)
}
let settingsAppliedOnce = false;
function applySettings(s, forceKeys) {
  // Customize controls hold unsaved edits (accent pickers, hero path,
  // animations/motion) until "Save customization". applySettings runs
  // on EVERY save/refresh, so rewriting those controls from the last
  // saved settings silently discarded the edits when the user clicked
  // a theme/nav/density button (immediate saves) in between. Only the
  // keys the triggering patch actually set are force-written; the
  // first apply and an explicit import (forceKeys === null) write all.
  const forceAll = forceKeys === null || !settingsAppliedOnce;
  const force = (key) => forceAll ||
    (forceKeys instanceof Set && forceKeys.has(key));
  settingsAppliedOnce = true;
  document.body.dataset.theme = s.theme || "midnight";
  const themeMeta = document.querySelector(
    'meta[name="theme-color"]');
  if (themeMeta)
    themeMeta.setAttribute("content", themeBgColor(s.theme));
  document.body.dataset.density = s.density || "comfortable";
  document.body.classList.toggle("no-anim", motionReduced(s));
  // Explicit Full motion must also win over the OS-level CSS
  // media query (styles.css gates its reduce block on this class):
  // before, choosing Full still left every CSS animation killed
  // on a reduced-motion OS while JS motion ran -- half on, half off.
  document.body.classList.toggle("motion-full",
    !!s.animations && s.motion === "full");
  // Accents go on <body>, not <html>: body[data-theme=...] rules
  // declare --accent on body itself, and a custom property declared
  // on an element beats the value inherited from its parent -- so
  // setting them on documentElement made the swatches/custom picker
  // do nothing in every theme except midnight (no body rule).
  document.body.style.setProperty("--accent", s.accent || "#ff2e63");
  document.body.style.setProperty("--accent2", s.accent2 || "#08d9d6");
  document.body.style.setProperty("--on-accent",
    onAccentColor(s.accent || "#ff2e63", s.accent2 || "#08d9d6"));
  document.body.style.setProperty("--on-accent2",
    onAccentColor(s.accent2 || "#08d9d6"));
  document.body.style.setProperty("--accent-text",
    accentTextColor(s.accent || "#ff2e63"));
  // Mark the active theme / accent pair so Customize shows state.
  document.querySelectorAll("button[data-theme]").forEach((b) => {
    const on = b.dataset.theme === (s.theme || "midnight");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  document.querySelectorAll("button[data-accent]").forEach((b) => {
    const on = b.dataset.accent === (s.accent || "#ff2e63") &&
               b.dataset.accent2 === (s.accent2 || "#08d9d6");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  // Nav layout / density are toggle groups too: mark the active one
  // like theme/accent (they showed no state at all before).
  document.querySelectorAll("button[data-nav]").forEach((b) => {
    const on = b.dataset.nav === (s.nav_layout || "vertical");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  document.querySelectorAll("button[data-density]").forEach((b) => {
    const on = b.dataset.density === (s.density || "comfortable");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  $("app").className = "nav-" + (s.nav_layout || "vertical");
  if (force("accent")) $("set-accent").value = s.accent || "#ff2e63";
  if (force("accent2")) $("set-accent2").value = s.accent2 || "#08d9d6";
  if (force("animations")) $("set-animations").checked = !!s.animations;
  if (force("motion")) $("set-motion").value = s.motion || "system";
  if (force("hero_media")) $("set-hero").value = s.hero_media || "";
  $("upd-auto").checked = !!s.auto_update;
  $("upd-interval").value = s.update_interval_hours || 24;
  $("upd-countdown").value = s.update_countdown_seconds ?? 60;
  // applySettings runs on EVERY save, so it must not clobber a
  // Relight folder the user typed/picked but has not generated
  // yet: only follow last_job_dir while the field is empty or
  // still shows the value we last applied.
  const relJob = $("rel-job");
  if (s.last_job_dir && (!relJob.value.trim() ||
      relJob.value === appliedLastJobDir)) {
    relJob.value = s.last_job_dir;
    appliedLastJobDir = s.last_job_dir;
  }
  if (s.profile) $("gen-profile").value = s.profile;
  // Pass cards follow the saved selection only when this save
  // actually set it (or first apply/import): an unrelated save
  // must not clobber a toggle whose own save is still in flight.
  if (force("passes") &&
      typeof setPassSelectionFromSettings === "function")
    setPassSelectionFromSettings(s.passes);
  else if (typeof renderPassCards === "function")
    renderPassCards();
  // Restore the Output Module choices saved by the last generate /
  // change: before v0.125.0 they were in settings.json but never
  // restored, so every launch silently reset to sequence/PNG/MP4.
  // Guard each select: a value the HTML no longer offers falls
  // back to the first option instead of leaving the control blank.
  const restoreSelect = (id, value, fallback) => {
    const el = $(id);
    el.value = value || fallback;
    if (!el.value) el.value = fallback;
  };
  // Device/alpha/collision/resume were never persisted: a restored
  // GPU profile came back with high-quality alpha unchecked (no
  // change event fires here), silently using the lite alpha model.
  restoreSelect("gen-device", s.device, "auto");
  restoreSelect("gen-onnx-provider", s.onnx_provider, "auto");
  $("gen-onnx-fp16").checked = s.onnx_fp16 === true;
  $("gen-alpha-quality").checked = !!s.alpha_quality;
  restoreSelect("gen-speed-profile", s.speed_profile, "balanced");
  restoreSelect("gen-alpha-size", String(s.alpha_size ?? 0), "0");
  restoreSelect("gen-depth-size", String(s.depth_size ?? 0), "0");
  restoreSelect("gen-depth-polarity", s.depth_polarity, "near-white");
  restoreSelect("gen-alpha-source", s.alpha_source, "auto");
  $("gen-marigold-steps").value = s.marigold_steps ?? 0;
  restoreSelect("gen-encode-preset", s.encode_preset || "", "");
  $("gen-keep-blinks").checked = s.keep_blinks !== false;
  $("gen-settings-in-output-name").checked =
    s.settings_in_output_name === true;
  // Restored controls get a truthful Will run line immediately
  // (no checkbox sync here: applySettings runs on every save, so
  // syncing would uncheck a deliberate manual force; profile /
  // alpha-size changes are what sync the box).
  if (typeof renderEffectiveSettings === "function")
    renderEffectiveSettings();
  restoreSelect("gen-collision", s.collision_policy, "overwrite");
  $("gen-resume").checked = s.resume !== false;
  restoreSelect("gen-output-mode", s.output_mode, "sequence");
  $("gen-exr-companion").checked = !!s.exr_companion;
  restoreSelect("gen-imgfmt", s.image_format, "png");
  restoreSelect("gen-container", s.video_container, "mp4");
  restoreSelect("gen-codec", s.video_codec, "h264");
  $("gen-crf").value = s.video_crf ?? 18;
  $("gen-fps").value = s.export_fps ?? 0;
  // Max width is a standing preference; trim start/end are
  // per-clip and deliberately never restored from settings.
  $("gen-max-width").value = s.max_width ?? 0;
  restoreSelect("rel-output-mode", s.relight_output_mode, "sequence");
  restoreSelect("rel-imgfmt", s.relight_image_format, "png");
  restoreSelect("rel-container", s.relight_video_container, "mp4");
  restoreSelect("rel-codec", s.relight_video_codec, "h264");
  $("rel-crf").value = s.relight_video_crf ?? 18;
  // Format Options + Relight EXR companion persist like the rest
  // of the Output Module. Only force-written on first apply /
  // import / a patch that set them, so an unrelated save does not
  // clobber a half-typed Format Options field.
  if (force("output_options") &&
      typeof restoreFormatOptions === "function") {
    const oo = s.output_options || {};
    restoreFormatOptions("gen", oo.gen);
    restoreFormatOptions("rel", oo.rel);
  }
  if (force("also_exr")) $("rel-also-exr").checked = s.also_exr === true;
  if (typeof renderRelightOutputModule === "function")
    renderRelightOutputModule();
  // Restoring a saved Video mode over a still input already in
  // the field must re-force sequence/EXR, not leave Video armed.
  if (typeof enforceFormatForInput === "function")
    enforceFormatForInput();
  else if (typeof renderOutputModule === "function")
    renderOutputModule();
  showHeroMedia(s.hero_media);
  if (typeof restoreCustomizePreview === "function")
    restoreCustomizePreview();
  if (typeof restoreWorkspace === "function")
    restoreWorkspace(s, forceAll);
  if (typeof applyBundle23Settings === "function")
    applyBundle23Settings(s);
  if (typeof applyBundle24Settings === "function")
    applyBundle24Settings(s, force("preview_quality"));
}

let heroMediaSeq = 0;
// URL of the hero that last failed to load/decode. applySettings
// re-runs showHeroMedia on EVERY save, so without this a failed
// hero was silently re-shown (black video box / broken image) and
// its note cleared by the next unrelated theme/nav save.
let heroFailedFor = "";
function heroFailNote(path) {
  const note = $("hero-note");
  if (note) note.textContent = "Hero media not shown: " + path +
    " — the file could not be loaded or decoded. Check it still " +
    "exists at that path (for video, that its codec plays in a " +
    "browser); the built-in artwork is shown instead.";
}
function syncHeroVideo() {
  const vid = $("hero-video");
  if (!vid || vid.hidden || !vid.getAttribute("src")) return;
  const homeActive = $("section-home").classList.contains("active");
  // Autoplaying hero video is motion: animations-off / reduced motion
  // (body.no-anim), a hidden window, or another section all pause it;
  // the CEP panel already did this for its background video, the
  // desktop hero autoplayed regardless.
  if (document.hidden || !homeActive ||
      document.body.classList.contains("no-anim")) {
    vid.pause();
  } else if (vid.paused) {
    const p = vid.play();
    if (p && p.catch) p.catch(() => {});
  }
}
document.addEventListener("visibilitychange", syncHeroVideo);
// OS reduced-motion can toggle while the app is open (Windows
// accessibility settings, macOS Reduce Motion): motionReduced reads
// the query live, but nothing re-applied it, so hero video/particles
// kept moving (or stayed stopped) until the next settings save.
// Re-apply from saved state only -- an empty force set, so unsaved
// Customize edits are not clobbered.
if (reducedMotionQuery.addEventListener)
  reducedMotionQuery.addEventListener("change", () => {
    if (state && state.settings &&
        Object.keys(state.settings).length)
      applySettings(state.settings, new Set());
    syncHeroVideo();
  });
async function showHeroMedia(path) {
  const img = $("hero-media"), vid = $("hero-video");
  const seq = ++heroMediaSeq;
  const kind = heroMediaKind(path);
  if (!path) {
    heroFailedFor = "";
    img.hidden = vid.hidden = true;
    vid.pause(); vid.removeAttribute("src"); img.removeAttribute("src");
    const note0 = $("hero-note");
    if (note0) note0.textContent = "";
    return;
  }
  const url = await fileUrl(path);
  if (seq !== heroMediaSeq) return; // a newer apply owns the hero
  if (!kind) {
    // Picker-offered types the hero cannot display (avi/tif/...):
    // say so instead of silently keeping the built-in art (or the
    // previous hero) as if the new one had loaded.
    img.hidden = vid.hidden = true; vid.pause();
    const note = $("hero-note");
    if (note) note.textContent = "Hero media not shown: " + path +
      " — use mp4/webm/mov/m4v/mkv, png/jpg/gif/webp/bmp/avif.";
    return;
  }
  // A moved/deleted hero file (or an undecodable codec in an
  // mp4/mkv) used to vanish silently: the element hid on error,
  // no note said why, and the next applySettings re-showed the
  // black box and cleared the note. Name the failure, keep the
  // element hidden until a load actually succeeds, and retry the
  // load on each apply so restoring the file + Save recovers it.
  const retrying = heroFailedFor === url;
  if (retrying) { img.removeAttribute("src");
                  vid.removeAttribute("src"); }
  const onError = () => {
    // Ignore a stale error from a hero the user already replaced.
    if (img.getAttribute("src") !== url &&
        vid.getAttribute("src") !== url) return;
    heroFailedFor = url;
    img.hidden = vid.hidden = true;
    heroFailNote(path);
  };
  img.onerror = vid.onerror = onError;
  const onLoaded = () => {
    if (img.getAttribute("src") !== url &&
        vid.getAttribute("src") !== url &&
        img.dataset.frozenFor !== url) return;
    heroFailedFor = "";
    const note = $("hero-note");
    if (note) note.textContent = "";
  };
  vid.oncanplay = () => { onLoaded(); vid.hidden = false;
                          syncHeroVideo(); };
  if (kind === "video") {
    img.hidden = true;
    vid.preload = "auto"; // a hidden retry must still reach canplay
    if (vid.getAttribute("src") !== url) vid.src = url;
    vid.hidden = retrying; // shown by oncanplay once it decodes
    syncHeroVideo();
  } else {
    vid.hidden = true; vid.pause();
    const freeze = heroAnimatedImage(path) &&
      document.body.classList.contains("no-anim");
    // Freeze the first frame (canvas -> still): animated images
    // cannot be paused. If the canvas is unavailable/tainted, hide
    // the hero rather than animate against the user's setting.
    // dataset.frozenFor tracks the still so toggling motion with
    // the same hero already loaded freezes/unfreezes too.
    let heroFreezeFailed = false;
    const freezeNow = () => {
      if (seq !== heroMediaSeq) return;
      try {
        const c = document.createElement("canvas");
        c.width = img.naturalWidth; c.height = img.naturalHeight;
        c.getContext("2d").drawImage(img, 0, 0);
        img.onload = null;
        img.dataset.frozenFor = url;
        img.src = c.toDataURL("image/png");
      } catch (e) {
        img.hidden = true;
        const note = $("hero-note");
        if (note) note.textContent = "Hero media not shown: " +
          path + " — it could not be frozen to a still for " +
          "reduced motion, so it is hidden rather than animated.";
        heroFreezeFailed = true;
      }
    };
    if (freeze && img.dataset.frozenFor === url &&
        img.getAttribute("src") !== url) {
      img.hidden = false; // already the frozen still
      onLoaded();
    } else if (img.getAttribute("src") !== url) {
      img.crossOrigin = "anonymous"; // /file sends ACAO: null
      img.onload = () => { onLoaded();
                           if (freeze) freezeNow();
                           if (!heroFreezeFailed)
                             img.hidden = false; };
      img.src = url;
      img.hidden = retrying; // shown by onload once it decodes
    } else if (freeze) {
      if (img.complete && img.naturalWidth) freezeNow();
      else img.onload = () => { onLoaded(); freezeNow();
                                if (!heroFreezeFailed)
                                  img.hidden = false; };
      img.hidden = heroFreezeFailed;
    } else img.hidden = false;
    if (heroFreezeFailed) return; // keep the freeze note below
  }
  const note = $("hero-note");
  if (note && kind && !retrying) note.textContent = "";
  else if (note && retrying) heroFailNote(path);
}

// Saves are serialised in the order the user made them and only
// the newest reply paints: overlapping saves used to race, and the
// slower OLDER response ran applySettings last, reverting the
// Generate/Relight control the user had just set.
let settingsSaveSeq = 0;
let settingsSaveChain = Promise.resolve();
function saveSettings(patch) {
  const seq = ++settingsSaveSeq;
  const run = settingsSaveChain.then(async () => {
    const r = await api("POST", "/api/settings", patch);
    if (!r || !r.settings)
      throw new Error((r && r.error) || "save failed");
    if (seq === settingsSaveSeq) {
      state.settings = r.settings;
      applySettings(state.settings, new Set(Object.keys(patch)));
    }
    return r.settings;
  });
  settingsSaveChain = run.catch(() => {});
  return run;
}

async function renderThumbs(el, previews, onPick) {
  // Two renders into one strip interleaved at the fileUrl await:
  // the older job's thumbnails appended into the newer strip.
  const seq = (el._thumbSeq = (el._thumbSeq || 0) + 1);
  el.innerHTML = "";
  for (const p of previews || []) {
    const btn = document.createElement("button");
    btn.className = "thumb";
    if (p.preset || p.id) btn.dataset.presetId = p.preset || p.id;
    if (btn.dataset.presetId &&
        btn.dataset.presetId === relightActivePresetId)
      btn.classList.add("active-preset");
    const img = document.createElement("img");
    img.alt = "";  // the label span names the button
    img.src = await fileUrl(p.path);
    if (seq !== el._thumbSeq) return;
    const label = document.createElement("span");
    label.textContent = p.label;
    btn.append(img, label);
    const entry = typeof lookPresetEntries === "function"
      ? lookPresetEntries().find(
          (e) => e.id === btn.dataset.presetId) : null;
    if (entry) {
      const kind = document.createElement("span");
      kind.className = "thumb-kind";
      kind.textContent = entry.category;
      btn.appendChild(kind);
      if (entry.description) btn.title = entry.description;
    }
    btn.addEventListener("click", () => onPick(p));
    el.appendChild(btn);
  }
}

// ---- Bundle 11 shared card helpers ----
// Licence/commercial truth as badges (Models + discovery): the
// engine's commercial class decides the colour and wording; an
// unknown licence must never paint as commercial-safe.
function commercialBadge(commercial) {
  if (commercial === "non-commercial")
    return { label: "Non-commercial weights", cls: "badge-bad",
      title: "Weights are non-commercial — do not use outputs " +
        "commercially under this licence" };
  if (commercial === "restricted")
    return { label: "Use restrictions", cls: "badge-warn",
      title: "Licence restricts some uses — read it before " +
        "commercial work" };
  if (commercial === "unknown")
    return { label: "Licence not stated", cls: "badge-warn",
      title: "No licence stated — check before commercial use" };
  if (commercial === "commercial" || commercial === "yes" ||
      commercial === "allowed")
    return { label: "Commercial use OK", cls: "badge-ok",
      title: "Licence allows commercial use (still read it)" };
  return { label: "Licence: check terms", cls: "badge-warn",
    title: "Commercial class not reported — check the licence" };
}
function licenceBadgesHtml(license, commercial) {
  const badge = commercialBadge(commercial);
  return `<span class="badge badge-licence" title="Licence">` +
    `${esc(license || "licence not stated")}</span>` +
    `<span class="badge ${badge.cls}" title="${esc(badge.title)}">` +
    `${esc(badge.label)}</span>`;
}
function fmtBytes(n) {
  n = Number(n) || 0;
  if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
  if (n >= 1048576) return Math.round(n / 1048576) + " MB";
  if (n >= 1024) return Math.round(n / 1024) + " KB";
  return n + " bytes";
}
function labelledRow(label, valueHtml) {
  return `<div class="labelled-row"><span class="row-label">` +
    `${esc(label)}</span><span class="row-value">${valueHtml}` +
    `</span></div>`;
}

// ---- Presets tab: one unified browser (bundle 11) ----
// Relight presets + custom presets + AMV/custom looks + CC stack
// presets in one searchable, categorised shelf. Pure builders so
// node tests can pin the unification without a DOM.
let presetBrowserLooks = [];
let presetBrowserCat = "All";
// 72 built-in looks + presets + stack presets is a wall, not a
// browser: cap the grid and expand on demand (search/category
// changes reset the cap).
let presetBrowserLimit = 24;
let presetBrowserFilterKey = "";
function buildPresetEntries(data) {
  data = data || {};
  const entries = [];
  for (const p of data.presets || [])
    entries.push({ kind: "relight", kindLabel: "Relight presets",
      name: p.label || p.id, id: p.id,
      category: p.category || "Built-in",
      description: p.description || "",
      meta: "Applies in Anime Relight",
      settings: p.settings || {} });
  for (const name of data.customPresets || [])
    entries.push({ kind: "custom-preset",
      kindLabel: "Custom presets", name, id: name,
      category: "Custom",
      description: "Your saved relight preset — kept across " +
        "updates.",
      meta: "Applies in Anime Relight" });
  for (const look of data.looks || [])
    entries.push({ kind: look.custom ? "custom-look" : "look",
      kindLabel: look.custom ? "Custom looks" : "AMV looks",
      name: look.name, id: look.name,
      category: look.custom ? "Custom" : "AMV Look",
      description: "Finish look — core grade as Color " +
        "Correction layers, or the Stage finish.",
      meta: "Color Correction · Stage & Looks" });
  const cats = data.stackCategories || {};
  for (const [name, stack] of Object.entries(
      data.stackPresets || {}))
    entries.push({ kind: "stack", kindLabel: "Stack presets",
      name, id: name,
      category: cats[name] ? `Starter look · ${cats[name]}`
        : "Stack preset",
      description: `${(stack || []).length} layer(s) of Color ` +
        "Correction tools.",
      meta: "Applies in Color Correction",
      layers: (stack || []).length });
  return entries;
}
function presetBrowserCategories(entries) {
  const kinds = [...new Set(entries.map((e) => e.kindLabel))];
  const relightCats = [...new Set(entries
    .filter((e) => e.kind === "relight")
    .map((e) => e.category))];
  return ["All", ...kinds, ...relightCats];
}
function presetEntryMatchesBrowser(entry, cat, query) {
  if (cat && cat !== "All" && entry.kindLabel !== cat &&
      entry.category !== cat) return false;
  const q = String(query || "").trim().toLowerCase();
  if (!q) return true;
  return (entry.name + " " + entry.kindLabel + " " +
    entry.category + " " + entry.description + " " + entry.meta)
    .toLowerCase().includes(q);
}
function presetEntriesNow() {
  return buildPresetEntries({
    presets: state.presets,
    customPresets: state.custom_presets,
    looks: presetBrowserLooks.length ? presetBrowserLooks
      : (typeof ccLooks !== "undefined" ? ccLooks : []),
    stackPresets: typeof ccPresets !== "undefined"
      ? ccPresets : {},
    stackCategories: typeof ccPresetCategories !== "undefined"
      ? ccPresetCategories : {},
  });
}
function openCcBrowserFor(name, cat) {
  goto("color");
  if (typeof ccSyncFromRelight === "function")
    ccSyncFromRelight("presets");
  const search = $("cc-look-search");
  if (search) search.value = name;
  if (typeof ccLookCat !== "undefined") ccLookCat = cat;
  if (typeof ccRenderLooks === "function") ccRenderLooks();
}
function renderPresets() {
  const browser = $("preset-browser");
  if (!browser) return;
  const focusKey = captureFocusKey(browser);
  const entries = presetEntriesNow();
  const cats = presetBrowserCategories(entries);
  if (!cats.includes(presetBrowserCat)) presetBrowserCat = "All";
  const chipsHost = $("preset-cats");
  if (chipsHost) {
    const chipFocus = captureFocusKey(chipsHost);
    chipsHost.innerHTML = cats.map((cat) =>
      `<button type="button" class="look-cat-chip` +
      `${cat === presetBrowserCat ? " on" : ""}" ` +
      `data-preset-cat="${esc(cat)}" ` +
      `data-focus-key="preset-cat:${esc(cat)}" ` +
      `aria-pressed="${cat === presetBrowserCat}">` +
      `${esc(cat)}</button>`).join("");
    chipsHost.querySelectorAll("[data-preset-cat]").forEach((b) =>
      b.addEventListener("click", () => {
        presetBrowserCat = b.dataset.presetCat;
        renderPresets();
      }));
    restoreFocusKey(chipsHost, chipFocus);
  }
  const query = ($("preset-search") || {}).value || "";
  const filterKey = presetBrowserCat + "\n" + query;
  if (filterKey !== presetBrowserFilterKey) {
    presetBrowserFilterKey = filterKey;
    presetBrowserLimit = 24;
  }
  const matching = entries.filter((e) =>
    presetEntryMatchesBrowser(e, presetBrowserCat, query));
  const shown = matching.slice(0, presetBrowserLimit);
  const stackNote = (typeof ccRegistry === "undefined" ||
      !ccRegistry.length)
    ? " Stack presets join once the Color Correction registry " +
      "loads." : "";
  const count = $("preset-count");
  if (count) count.textContent = entries.length
    ? `${matching.length} of ${entries.length} preset(s), look(s) ` +
      `and stack preset(s)` +
      (presetBrowserCat !== "All"
        ? ` in ${presetBrowserCat}` : "") +
      (query.trim() ? ` matching “${query.trim()}”` : "") +
      "." + stackNote
    : "Loading presets, looks and stack presets…" + stackNote;
  const cardActions = (e) => {
    if (e.kind === "relight")
      return `<button data-preset="${esc(e.id)}">` +
        `Use in Relight</button>`;
    if (e.kind === "custom-preset")
      return `<button data-use-custom="${esc(e.name)}">` +
        `Use in Relight</button>` +
        `<button data-focus-key="dup:${esc(e.name)}" ` +
        `data-duplicate-preset="${esc(e.name)}" ` +
        `aria-label="Duplicate custom preset ${esc(e.name)}">` +
        `Duplicate</button>` +
        `<button data-export-preset="${esc(e.name)}">` +
        `Export file</button>` +
        `<button data-focus-key="del:${esc(e.name)}" ` +
        `data-del-preset="${esc(e.name)}">Delete</button>`;
    if (e.kind === "look" || e.kind === "custom-look")
      return `<button data-look-cc="${esc(e.name)}" ` +
        `data-look-cc-cat="${e.kind === "custom-look"
          ? "Custom looks" : "AMV Looks"}">` +
        `Open in Color Correction</button>` +
        `<button data-look-stage="${esc(e.name)}">` +
        `Use in Stage</button>`;
    return `<button data-stack-apply="${esc(e.name)}">` +
      `Apply in Color Correction</button>` +
      `<button data-stack-cc="${esc(e.name)}">` +
      `Find in Looks browser</button>`;
  };
  browser.innerHTML = shown.length ? shown.map((e) => {
    const chips = e.kind === "relight" &&
        typeof lookColourChips === "function"
      ? `<span class="look-chips">` +
        lookColourChips(e.settings).map((c) =>
          `<span class="look-chip" style="background:${esc(c)}">` +
          `</span>`).join("") + `</span>` : "";
    return `<div class="card preset-card">` +
      `<div class="ext-head"><h3>${esc(e.name)}</h3>` +
      `<span class="pill">${esc(e.kindLabel)}</span></div>` +
      chips +
      `<div class="badge-row"><span class="badge">` +
      `${esc(e.category)}</span></div>` +
      (e.description ? `<p>${esc(e.description)}</p>` : "") +
      labelledRow("Where it applies", esc(e.meta)) +
      `<div class="card-actions">${cardActions(e)}</div></div>`;
  }).join("")
    : `<div class="card empty-state"><p>` +
      (entries.length
        ? "Nothing matches — clear the search or pick All."
        : "No built-in presets loaded yet — they arrive with " +
          "the engine " +
          "status; dial in a look in Anime Relight and save it.") +
      `</p></div>`;
  if (matching.length > shown.length) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "show-more";
    more.dataset.focusKey = "preset-show-more";
    more.textContent = `Show all ${matching.length} ` +
      `(${matching.length - shown.length} more)`;
    more.addEventListener("click", () => {
      presetBrowserLimit = matching.length;
      renderPresets();
    });
    browser.appendChild(more);
  }
  browser.querySelectorAll("[data-preset]").forEach((b) =>
    b.addEventListener("click", () => {
      goto("relight"); renderRelight(b.dataset.preset);
    }));
  browser.querySelectorAll("[data-use-custom]").forEach((b) =>
    b.addEventListener("click", () => {
      goto("relight"); renderRelight(b.dataset.useCustom);
    }));
  browser.querySelectorAll("[data-look-cc]").forEach((b) =>
    b.addEventListener("click", () =>
      openCcBrowserFor(b.dataset.lookCc, b.dataset.lookCcCat)));
  browser.querySelectorAll("[data-look-stage]").forEach((b) =>
    b.addEventListener("click", () => {
      const sel = $("stage-look");
      const known = sel && [...sel.options].some(
        (o) => o.value === b.dataset.lookStage);
      goto("stage");
      if (known) {
        sel.value = b.dataset.lookStage;
        $("stage-status").textContent =
          `Finish look “${b.dataset.lookStage}” selected — ` +
          "composite to preview it.";
      } else {
        $("stage-status").textContent =
          `Look “${b.dataset.lookStage}” is not in the Stage ` +
          "picker yet — it loads with the looks list; try again " +
          "in a moment.";
      }
    }));
  browser.querySelectorAll("[data-stack-cc]").forEach((b) =>
    b.addEventListener("click", () =>
      openCcBrowserFor(b.dataset.stackCc, "Stack presets")));
  browser.querySelectorAll("[data-stack-apply]").forEach((b) =>
    b.addEventListener("click", () => {
      const presetName = b.dataset.stackApply;
      goto("color");
      if (typeof ccSyncFromRelight === "function")
        ccSyncFromRelight("presets");
      if (typeof ccApplyStackEntries === "function" &&
          typeof ccPresets !== "undefined" &&
          ccPresets[presetName]) {
        ccSelectedPreset = presetName;
        const nameBox = $("cc-preset-name");
        if (nameBox) nameBox.value = presetName;
        ccApplyStackEntries(ccPresets[presetName],
          `preset “${presetName}”`, false);
      } else if (typeof ccStatus === "function") {
        ccStatus(`Stack preset “${presetName}” is not loaded ` +
          "yet — " +
          "the registry loads with Color Correction.");
      }
    }));
  // Duplicate: tweak a variant without overwriting the original.
  browser.querySelectorAll("[data-duplicate-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const presetName = b.dataset.duplicatePreset;
      stashFocusKey(browser, b);
      b.disabled = true;
      const r = await api("POST", "/api/custom-preset",
        { duplicate: presetName }).catch((e) => ({ error: e.message }));
      if (!r || r.error || !Array.isArray(r.custom_presets)) {
        b.disabled = false;
        $("preset-status").textContent = "Duplicate failed: " +
          ((r && r.error) || "engine returned no preset list");
        return;
      }
      state.custom_presets = r.custom_presets;
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
      $("preset-status").textContent =
        `Duplicated “${presetName}” as “${r.saved || "a copy"}” — ` +
        "the original is untouched.";
      showToast(`Duplicated preset “${presetName}”`, "success");
    }));
  browser.querySelectorAll("[data-export-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const r = await api("POST", "/api/custom-preset",
        { export: b.dataset.exportPreset }).catch((e) => ({ error: e.message }));
      if (!r || r.error || !r.export) {
        showToast("Preset export failed: " +
          ((r && r.error) || "export failed"), "error");
        return;
      }
      downloadJson(r.export,
        b.dataset.exportPreset.replace(/[^\w-]+/g, "-") + ".amvfx-preset.json");
    }));
  browser.querySelectorAll("[data-del-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const presetName = b.dataset.delPreset;
      // One misclick used to destroy a kept-forever preset with no
      // confirm, and an error response set custom_presets to
      // undefined so renderPresets threw and broke the list.
      if (!confirm(`Delete custom preset “${presetName}”? ` +
          "This cannot be undone — export it first if you want a copy."))
        return;
      stashFocusKey(browser, b);
      b.disabled = true;
      const r = await api("POST", "/api/custom-preset",
        { name: presetName, delete: true })
        .catch((e) => ({ error: e.message }));
      if (!r || r.error || !Array.isArray(r.custom_presets)) {
        b.disabled = false;
        $("preset-status").textContent = "Delete failed: " +
          ((r && r.error) || "engine returned no preset list");
        return;
      }
      state.custom_presets = r.custom_presets;
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
      $("preset-status").textContent =
        `Deleted custom preset “${r.deleted || presetName}”.`;
      showToast(`Deleted custom preset “${r.deleted || presetName}”`,
        "success");
    }));
  renderLookCards(); // studio Looks column follows preset state
  restoreFocusKey(browser, focusKey);
}
const presetSearchBox = $("preset-search");
if (presetSearchBox)
  presetSearchBox.addEventListener("input", renderPresets);


$("preset-import").addEventListener("click", () =>
  $("preset-import-file").click());
$("preset-import-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    const existing = existingCustomName(state.custom_presets,
      data && data.name);
    if (existing && !confirmReplaceCustom("preset", existing)) {
      $("preset-status").textContent =
        `Import cancelled — existing preset “${existing}” kept.`;
      return;
    }
    const r = await api("POST", "/api/custom-preset", { import: data });
    if (!r || r.error || !Array.isArray(r.custom_presets))
      throw new Error((r && r.error) ||
        "engine returned no preset list");
    state.custom_presets = r.custom_presets;
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
    $("preset-status").textContent = r.replaced
      ? `Replaced custom preset “${r.replaced}” with the ` +
        `imported “${r.saved || data.name}” — kept across updates.`
      : `Imported preset “${r.saved || data.name}” — kept across updates.`;
  } catch (err) {
    $("preset-status").textContent = "Import failed: " + err.message;
  }
});

// ---- Extensions tab: one card per host (bundle 11) ----
// AE / Blender / Resolve sync a payload copy into the host app;
// Fusion / Nuke layouts are generated per job (no host copy).
// Pure grouping/summary helpers, node-tested.
const HOST_CARDS = [
  { key: "ae", label: "After Effects", syncHost: "ae",
    hosts: ["After Effects"] },
  { key: "blender", label: "Blender", syncHost: "blender",
    hosts: ["Blender"] },
  { key: "resolve", label: "DaVinci Resolve",
    syncHost: "resolve", hosts: ["DaVinci Resolve"] },
  { key: "fusion", label: "Fusion", syncHost: null,
    hosts: ["Fusion / Nuke"],
    generated: "AMVFX_Fusion.setting in the job folder — " +
      "paste or drag it into a Fusion comp." },
  { key: "nuke", label: "Nuke", syncHost: null,
    hosts: ["Fusion / Nuke"],
    generated: "AMVFX_Nuke.nk in the job folder — paste it " +
      "into the Nuke node graph." },
];
function hostKeyForSyncRow(name) {
  const n = String(name || "");
  if (n.startsWith("After Effects")) return "ae";
  if (n.startsWith("Blender")) return "blender";
  if (n.startsWith("DaVinci Resolve")) return "resolve";
  return "custom";
}
function syncSummary(rows) {
  rows = rows || [];
  const counts = {};
  for (const r of rows)
    counts[r.status] = (counts[r.status] || 0) + 1;
  const bad = (counts.error || 0) + (counts.skipped || 0);
  const behind = (counts.stale || 0) + (counts.missing || 0);
  let state = "not-detected", label = "not detected";
  if (rows.length && bad) {
    state = "error";
    label = `${bad} could not sync`;
  } else if (rows.length && behind) {
    state = "behind";
    label = `${behind} need${behind === 1 ? "s" : ""} sync`;
  } else if (rows.length) {
    state = "current";
    label = "synced · current";
  }
  return { counts, state, label, total: rows.length };
}
function extensionHostGroups(extensions, syncRows) {
  const groups = HOST_CARDS.map((card) => ({
    ...card,
    extensions: (extensions || []).filter(
      (e) => card.hosts.includes(e.host)),
    syncRows: (syncRows || []).filter(
      (r) => hostKeyForSyncRow(r.name) === card.key),
  }));
  const known = new Set(HOST_CARDS.flatMap((c) => c.hosts));
  const customHosts = [...new Set((extensions || [])
    .filter((e) => !known.has(e.host)).map((e) => e.host))];
  for (const host of customHosts)
    groups.push({ key: "custom:" + host, label: host,
      syncHost: null, hosts: [host],
      extensions: (extensions || []).filter(
        (e) => e.host === host),
      syncRows: [] });
  for (const g of groups) g.summary = syncSummary(g.syncRows);
  return groups;
}
let extSyncBusy = false;
function syncStatusPill(status) {
  const cls = status === "current" || status === "updated"
    ? "on" : status === "error" || status === "skipped"
      ? "warn" : "";
  return `<span class="pill ${cls}">${esc(status)}</span>`;
}
function syncRowsHtml(rows) {
  if (!rows || !rows.length)
    return `<p class="hint">No host install detected yet — ` +
      `install the host app, then Sync.</p>`;
  return rows.map((r) =>
    `<div class="sync-row"><div class="sync-row-head">` +
    `<b>${esc(r.name)}</b>${syncStatusPill(r.status)}` +
    (r.version ? `<span class="badge">v${esc(r.version)}</span>`
      : "") + `</div>` +
    (r.destination
      ? labelledRow("Installs to",
          `<code>${esc(r.destination)}</code>`) : "") +
    (r.detail ? `<p class="hint">${esc(r.detail)}</p>` : "") +
    `</div>`).join("");
}
function renderExtensions() {
  const host = $("extension-list");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  const syncRows = state.extension_sync || [];
  const groups = extensionHostGroups(state.extensions, syncRows);
  const status = $("extensions-status");
  if (status) {
    if (state.extension_sync_error) {
      status.textContent = state.extension_sync_error +
        " — host cards show payload state only.";
    } else {
      const syncable = groups.filter((g) => g.syncHost);
      const current = syncable.filter(
        (g) => g.summary.state === "current").length;
      const behind = syncable.filter((g) =>
        g.summary.state === "behind" ||
        g.summary.state === "error").length;
      const absent = syncable.filter(
        (g) => g.summary.state === "not-detected").length;
      status.textContent =
        `App v${state.version || "?"} · ${current} host(s) ` +
        `synced current` +
        (behind ? ` · ${behind} need sync` : "") +
        (absent ? ` · ${absent} not detected` : "") +
        " · Fusion/Nuke layouts generate per job.";
    }
  }
  if (!state.extensions || !state.extensions.length) {
    host.innerHTML = `<div class="card empty-state"><p>` +
      `No extensions found — host integrations load with the ` +
      `engine status.</p></div>`;
    return;
  }
  host.innerHTML = groups.map((g) => {
    const payloadMissing = g.extensions.some(
      (e) => e.present === false);
    const summaryPill = g.generated
      ? `<span class="pill on">generated per job</span>`
      : payloadMissing
        ? `<span class="pill warn">payload missing</span>`
        : `<span class="pill ${g.summary.state === "current"
            ? "on" : g.summary.state === "not-detected"
              ? "" : "warn"}">${esc(g.summary.label)}</span>`;
    const extHtml = g.extensions.map((e) =>
      `<div class="host-ext"><div class="ext-head">` +
      `<h4>${esc(e.name)}</h4>` +
      `<span class="pill ${e.present === false ? "warn"
        : e.enabled ? "on" : ""}">${
        e.present === false ? "payload missing"
          : e.enabled ? "enabled" : "off"}</span></div>` +
      `<p>${esc(e.description)}</p>` +
      labelledRow("Version",
        `v${esc(e.version)}${e.builtin ? " (app version)"
          : " · custom"}`) +
      (e.entry ? labelledRow("Payload",
        `<code>${esc(e.entry)}</code>`) : "") +
      `<p class="hint">${e.present === false
        ? "Not found in the app folder (" + esc(e.entry || "") +
          ") — re-run the installer (Install / Update) to " +
          "repair the payload; Sync cannot copy what is not there."
        : esc(e.install_hint || "")}</p>` +
      `<button data-focus-key="ext:${esc(g.key)}:${esc(e.id)}" ` +
      `data-ext="${esc(e.id)}" data-on="${e.enabled ? 0 : 1}">` +
      `${e.enabled ? "Disable" : "Enable"}</button></div>`
    ).join("");
    const syncHtml = g.generated
      ? labelledRow("Installs to", esc(g.generated)) +
        `<p class="hint">No host copy to keep in sync — the ` +
        `layout is written from the job folder each time, so ` +
        `it always matches the app.</p>`
      : g.syncHost
        ? `<div class="host-sync"><h4>Host copies</h4>` +
          syncRowsHtml(g.syncRows) + `</div>`
        : `<p class="hint">Custom extension — installed from ` +
          `its manifest in ~/.amvfx/extensions/; AMVFX does ` +
          `not sync it into a host app.</p>`;
    const syncBtn = g.syncHost
      ? `<button${extSyncBusy ? " disabled" : ""} ` +
        `data-focus-key="sync:${esc(g.key)}" ` +
        `data-sync-host="${esc(g.syncHost)}" ` +
        `aria-label="Sync ${esc(g.label)} extension">` +
        `${extSyncBusy ? "Syncing…" : "Sync " + esc(g.label)}` +
        `</button>`
      : `<button disabled title="Nothing to sync — ` +
        `${g.generated ? "layouts generate per job"
          : "custom extensions are not synced by AMVFX"}">` +
        `Sync not needed</button>`;
    return `<div class="card host-card"><div class="ext-head">` +
      `<h3>${esc(g.label)}</h3>${summaryPill}</div>` +
      labelledRow("App version", "v" + esc(state.version || "?")) +
      extHtml + syncHtml +
      `<div class="card-actions">${syncBtn}</div></div>`;
  }).join("");
  host.querySelectorAll("[data-ext]").forEach((b) =>
    b.addEventListener("click", async () => {
      stashFocusKey(host, b);
      b.disabled = true;
      const r = await api("POST", "/api/extension/toggle",
        { id: b.dataset.ext, enabled: b.dataset.on === "1" })
        .catch((e) => ({ error: e.message }));
      if (!r || r.error || !Array.isArray(r.extensions)) {
        b.disabled = false;
        showToast("Extension toggle failed: " +
          ((r && r.error) || "engine returned no extension list"),
          "error");
        return;
      }
      state.extensions = r.extensions; renderExtensions();
    }));
  host.querySelectorAll("[data-sync-host]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (extSyncBusy) return;
      extSyncBusy = true;
      stashFocusKey(host, b);
      renderExtensions();
      const label = b.textContent;
      try {
        const r = await api("POST", "/api/extensions/sync",
          { host: b.dataset.syncHost });
        if (!r || r.error)
          throw new Error((r && r.error) ||
            "no reply from the engine");
        if (Array.isArray(r.extension_sync_status))
          state.extension_sync = r.extension_sync_status;
        const rows = r.extension_sync || [];
        const bad = rows.filter((e) =>
          e.status === "error" || e.status === "skipped");
        const statusEl = $("extensions-status");
        extSyncBusy = false;
        renderExtensions();
        if (typeof renderUpdateSync === "function")
          renderUpdateSync();
        if (statusEl) statusEl.textContent = bad.length
          ? `${label} finished with problems — see the host ` +
            "card rows."
          : rows.length
            ? `${label} done — host copies are at the app ` +
              "version. Restart the host app to load them."
            : `${label}: no install detected; nothing to sync.`;
      } catch (e) {
        extSyncBusy = false;
        renderExtensions();
        const statusEl = $("extensions-status");
        if (statusEl) statusEl.textContent =
          "Extension sync failed: " + e.message;
      }
    }));
  restoreFocusKey(host, focusKey);
  if (typeof renderUpdateSync === "function") renderUpdateSync();
}


// Status refreshes race: the Models Refresh button, the refresh
// after a model job, and the refresh after a Relight preset save can
// all be in flight at once, and the slower OLDER response used to
// overwrite the newer state (stale model counts / preset lists
// painted over fresh ones). A sequence number drops stale replies,
// stale failures included; the caller learns whether its refresh
// was the one applied.
let statusRefreshSeq = 0;
let lastStatusRefreshAt = "";
async function refreshStatus() {
  const seq = ++statusRefreshSeq;
  let fresh;
  try {
    fresh = await api("GET", "/api/status");
  } catch (e) {
    if (seq !== statusRefreshSeq) return false;
    throw e;
  }
  if (seq !== statusRefreshSeq) return false;  // newer refresh owns state
  if (!fresh || fresh.error || !fresh.settings) {
    const why = (fresh && fresh.error) ||
      "engine returned no status";
    if (typeof showEngineOffline === "function")
      showEngineOffline(why);
    throw new Error(why);
  }
  state = fresh;
  if (typeof hideEngineOffline === "function")
    hideEngineOffline();
  lastStatusRefreshAt = new Date().toLocaleTimeString();
  $("version").textContent = "v" + state.version + " · desktop";
  $("home-status").textContent =
    `Engine ready · ${state.extensions.filter((e) => e.enabled).length} ` +
    `extensions enabled · ${state.custom_presets.length} custom presets`;
  applySettings(state.settings);
  renderSettingsNote();
  renderPresets(); renderExtensions(); renderModels(); renderDeviceHint();
  renderUpdateJourney(); renderUpdateSync();
  renderFfmpegStatus(state.ffmpeg);
  renderHistory(state.history);
  renderHome();
  // A pass-tool list that failed to load at startup (engine not
  // ready yet) repopulates on the next successful status refresh
  // instead of staying empty until relaunch.
  if (typeof loadPassTools === "function") loadPassTools();
  return true;
}


// ---- Home dashboard (bundle 6) ----
// Pure builder (node-tested): system-status cards from the status
// payload only -- every value shown is one the engine reported,
// and each card names the section that fixes/uses it.
function homeSystemCards(s) {
  s = s || {};
  const models = Array.isArray(s.models) ? s.models : [];
  const installed = models.filter((m) => m && m.installed).length;
  const partial = models.filter((m) => m && m.state === "partial").length;
  const exts = Array.isArray(s.extensions) ? s.extensions : [];
  const ff = s.ffmpeg || {};
  const dev = s.devices || {};
  const onnx = dev.onnx || {}, torch = dev.torch || {};
  const running = Array.isArray(s.running_jobs) ? s.running_jobs : [];
  return [
    { label: "Engine", section: "updates",
      value: s.version ? "v" + s.version : "not reported",
      detail: running.length
        ? running.length + " job(s) running: " +
          running.map((r) => r.kind || "job").join(", ")
        : "Ready — no jobs running." },
    { label: "Models", section: "models",
      value: models.length ? installed + " / " + models.length +
        " installed" : "none reported",
      detail: partial ? partial + " partial download(s) — Repair " +
          "resumes them in Models."
        : installed ? "Pass models are on disk."
        : "Install the lite profile to generate your first passes." },
    { label: "FFmpeg", section: "generate",
      value: ff.available ? "Ready" : "Not installed yet",
      detail: ff.available ? "Video output available (" +
          (ff.source || "found") + ")."
        : "Sequences/EXR work without it; video installs it." },
    { label: "Device", section: "generate",
      value: (onnx.provider || "?") + " · torch " +
        (torch.device || "?"),
      detail: onnx.fallback_reason ||
        "Alpha/depth provider and Marigold device as detected." },
    { label: "Extensions", section: "extensions",
      value: exts.filter((e) => e && e.enabled).length + " / " +
        exts.length + " enabled",
      detail: "After Effects, Blender, Resolve host copies." },
    { label: "Presets", section: "presets",
      value: (Array.isArray(s.custom_presets)
        ? s.custom_presets.length : 0) + " custom",
      detail: "Plus built-in relight presets and Color " +
        "Correction looks/stack presets." },
  ];
}
function homeFirstRun(s) {
  const history = s && Array.isArray(s.history) ? s.history : [];
  return history.length === 0;
}
function renderHome() {
  const recent = $("home-recent"), system = $("home-system");
  if (!recent || !system) return;
  const first = $("home-first-run");
  if (first) first.hidden = !homeFirstRun(state);
  const rows = (Array.isArray(state.history)
    ? state.history : []).slice(0, 5);
  if (!rows.length) {
    recent.innerHTML = "<div class='home-empty'><p>No jobs yet. " +
      "Generate passes from a clip or image and the job will " +
      "appear here, ready to relight or grade.</p>" +
      "<button type='button' class='primary' data-home-goto=" +
      "'generate'>Generate your first passes</button></div>";
  } else {
    recent.innerHTML = rows.map((e, idx) => {
      const when = String(e.time || "").slice(0, 16)
        .replace("T", " ");
      const detail = [when, e.profile,
        e.frames ? e.frames + " frame(s)" : "", e.resolution]
        .filter(Boolean).join(" · ");
      const actions = e.available && e.output
        ? `<button type="button" data-home-open="${idx}">Relight</button>` +
          `<button type="button" data-home-color="${idx}">` +
          "Color Correction</button>"
        : `<span class="pill">${esc(e.status ||
            "folder missing")}</span>` +
          `<button type="button" data-home-goto="generate">` +
          "Generate again</button>";
      return `<div class="home-recent-row"><div ` +
        `class="home-recent-main"><b>${esc(e.input || "job")}</b>` +
        `<span>${esc(detail)}</span></div>` +
        `<div class="home-recent-actions">${actions}</div></div>`;
    }).join("");
  }
  system.innerHTML = homeSystemCards(state).map((c) =>
    `<button type="button" class="home-stat" ` +
    `data-home-goto="${esc(c.section)}" aria-label="` +
    `${esc(c.label)}: ${esc(c.value)}. Open ${esc(c.section)}">` +
    `<span class="home-stat-label">${esc(c.label)}</span>` +
    `<b>${esc(c.value)}</b><span>${esc(c.detail)}</span></button>`
  ).join("");
  document.querySelectorAll("#section-home [data-home-goto]")
    .forEach((b) => b.addEventListener("click", () =>
      goto(b.dataset.homeGoto)));
  recent.querySelectorAll("[data-home-open]").forEach((b) =>
    b.addEventListener("click", () => {
      const e = rows[Number(b.dataset.homeOpen)];
      if (!e || !e.output) return;
      $("rel-job").value = e.output;
      goto("relight"); loadRelightSequence();
    }));
  recent.querySelectorAll("[data-home-color]").forEach((b) =>
    b.addEventListener("click", () => {
      const e = rows[Number(b.dataset.homeColor)];
      if (!e || !e.output) return;
      $("cc-job").value = e.output;
      $("rel-job").value = e.output;
      goto("color");
      if (typeof scheduleCcPreview === "function")
        scheduleCcPreview();
    }));
}

// ---- recent jobs (Generate history/library) ----
function renderHistory(entries) {
  const el = $("gen-history");
  if (!el) return;
  if (typeof renderHome === "function" &&
      Array.isArray(state.history)) renderHome();
  const rows = Array.isArray(entries) ? entries : [];
  if (!rows.length) {
    el.innerHTML = "<p class=\"hint\">No jobs yet — generate passes " +
      "and they will be listed here with profile, output mode and folder.</p>";
    return;
  }
  el.innerHTML = rows.map((e, idx) => {
    const when = String(e.time || "").slice(0, 16).replace("T", " ");
    const mode = [e.output_mode, e.resumed ? "reused" : ""]
      .filter(Boolean).join(" · ");
    const hr = e.hold_report;
    const held = hr && Number(hr.count) > 0
      ? `${hr.count}/${hr.frames} held frames reused` : "";
    const cuts = Array.isArray(e.scene_cuts) ? e.scene_cuts : [];
    const cutNote = cuts.length
      ? `${cuts.length} scene cut(s) at frame(s) ` +
        cuts.slice(0, 12).join(", ") : "";
    const detail = [when, e.profile, mode,
      e.frames ? e.frames + " frame(s)" : "", e.resolution,
      Array.isArray(e.passes) ? e.passes.join(", ") : "",
      held, cutNote,
      e.depth_convention ? "depth " + e.depth_convention : ""]
      .filter(Boolean).join(" · ");
    const sheet = e.contact_sheet
      ? `<img class="result-img" data-contact-sheet="${esc(e.contact_sheet)}" ` +
        `alt="Pass-monitor contact sheet for ${esc(e.input || "job")}">` : "";
    const missing = Array.isArray(e.missing_passes)
      ? e.missing_passes : [];
    const avail = e.available
      ? `<button type="button" data-history-open="${idx}" ` +
        `aria-label="Open ${esc(e.input || "job")} in Relight">Open in Relight</button> ` +
        `<button type="button" data-history-stage="${idx}" ` +
        `aria-label="Open ${esc(e.input || "job")} in Stage and Looks">Open in Stage &amp; Looks</button>` +
        (e.status === "partial" && missing.length
          ? ` <span class="pill">missing: ${esc(missing.join(", "))}` +
            ` — opens degraded</span>` : "")
      : `<span class="pill">${{
          folder_missing: "folder missing",
          manifest_missing: "manifest missing",
          manifest_corrupt: "manifest corrupt — regenerate the job",
          passes_missing: "pass files missing" +
            (missing.length ? `: ${esc(missing.join(", "))}` : ""),
        }[e.status] || (e.output_exists
          ? "manifest missing" : "folder missing")}</span>`;
    return `<div class="card"><h3>${esc(e.input || "job")}</h3>` +
      `<p>${esc(detail)}</p><p>${esc(e.output || "")}</p>${sheet}${avail}</div>`;
  }).join("");
  el.querySelectorAll("[data-history-open]").forEach((b) =>
    b.addEventListener("click", () => {
      const e = rows[Number(b.dataset.historyOpen)];
      if (!e || !e.output) return;
      $("rel-job").value = e.output;
      goto("relight");
      loadRelightSequence();
    }));
  el.querySelectorAll("[data-history-stage]").forEach((b) =>
    b.addEventListener("click", () => {
      const e = rows[Number(b.dataset.historyStage)];
      if (!e || !e.output) return;
      // Stage accepts a job folder as the character; dispatching
      // input invalidates any stale composite from the old inputs.
      $("stage-char").value = e.output;
      $("stage-char").dispatchEvent(new Event("input"));
      goto("stage");
    }));
  // Pass-monitor sheets load through the same tokened /file URL
  // as preset thumbs; a sheet deleted since annotation just
  // stays alt text instead of breaking the history list.
  el.querySelectorAll("[data-contact-sheet]").forEach(async (img) => {
    try { img.src = await fileUrl(img.dataset.contactSheet); }
    catch (e) { /* alt text names the sheet */ }
  });
}
let historyClearBusy = false;
$("gen-history-clear").addEventListener("click", async () => {
  if (historyClearBusy) return;
  const jobCount = Array.isArray(state.history) ? state.history.length : 0;
  if (!jobCount) {
    $("gen-history-status").textContent = "History is already empty.";
    return;
  }
  if (!confirm(`Clear the ${jobCount} job(s) from history? ` +
               "The job folders themselves are untouched."))
    return;
  historyClearBusy = true;
  $("gen-history-clear").disabled = true;
  try {
    const r = await api("POST", "/api/history/clear", {});
    if (!r || r.error) {
      // A failed delete hands back the surviving rows: keep them
      // on screen instead of claiming a clear that never happened.
      if (r && Array.isArray(r.history)) {
        state.history = r.history; renderHistory(r.history);
      }
      throw new Error((r && r.error) || "clear failed");
    }
    state.history = [];
    renderHistory([]);
    $("gen-history-status").textContent = r.already_empty
      ? "History was already empty."
      : `History cleared (${r.cleared_count ?? jobCount} job(s) removed; ` +
        "job folders themselves are untouched).";
  } catch (e) {
    $("gen-history-status").textContent = "Error: " + e.message;
  } finally {
    historyClearBusy = false;
    $("gen-history-clear").disabled = false;
  }
});

// Pass-monitor contact sheet in the Generate result: shown only
// for the job on screen (cleared with the old previews on a new
// run / error / input change), caption naming scene cuts and any
// missing/empty passes the sheet report found.
async function renderContactSheet(result) {
  const box = $("gen-contact-sheet");
  if (!box) return;
  const sheet = result && result.contact_sheet;
  const cuts = Array.isArray(result && result.scene_cuts)
    ? result.scene_cuts : [];
  if (!sheet || !sheet.path) { box.hidden = true; return; }
  const noted = [];
  if (Array.isArray(sheet.missing_passes) && sheet.missing_passes.length)
    noted.push("missing: " + sheet.missing_passes.join(", "));
  if (Array.isArray(sheet.empty_passes) && sheet.empty_passes.length)
    noted.push("empty (all-zero): " + sheet.empty_passes.join(", "));
  $("gen-contact-sheet-caption").textContent =
    `Pass monitor: ${sheet.path} — ` +
    `${(sheet.passes || []).join(", ")} x frame(s) ` +
    `${(sheet.keyframes || []).join(", ")}` +
    (cuts.length ? ` · ${cuts.length} scene cut(s) at frame(s) ` +
      cuts.slice(0, 12).join(", ") : " · no scene cuts") +
    (noted.length ? ` · ${noted.join("; ")}` : "");
  box.hidden = false;
  try {
    $("gen-contact-sheet-img").src =
      (await fileUrl(sheet.path)) + "&t=" + Date.now();
  } catch (e) { box.hidden = true; }
}
function clearContactSheet() {
  const box = $("gen-contact-sheet");
  if (box) box.hidden = true;
  const img = $("gen-contact-sheet-img");
  if (img) img.removeAttribute("src");
}

// ---- generate ----
// Effective-settings truth: mirror of amvfx/speed.py PROFILES +
// resolve() so the "Will run" line is live on every control
// change; the preflight probe's effective_settings (engine truth)
// overwrites it when a probe returns. Keep the two in sync --
// tests pin both against the same cases.
const SPEED_PROFILES = {
  ultra: { alpha_size: 512, depth_size: 196, marigold_steps: 1,
    encode_preset: "ultrafast", max_width_cap: 1280 },
  speed: { alpha_size: 512, depth_size: 256, marigold_steps: 2,
    encode_preset: "veryfast", max_width_cap: 0 },
  balanced: { alpha_size: 512, depth_size: 384, marigold_steps: 4,
    encode_preset: "medium", max_width_cap: 0 },
  quality: { alpha_size: 1024, depth_size: 518, marigold_steps: 8,
    encode_preset: "slow", max_width_cap: 0 } };
function computeEffectiveSettings(profile, alphaQuality, alphaSize,
    depthSize, marigoldSteps, encodePreset, keepBlinks) {
  const base = SPEED_PROFILES[profile] || SPEED_PROFILES.balanced;
  const eff = { speed_profile: SPEED_PROFILES[profile] ? profile
      : "balanced", alpha_size: base.alpha_size,
    depth_size: base.depth_size,
    marigold_steps: base.marigold_steps,
    encode_preset: base.encode_preset,
    max_width_cap: base.max_width_cap,
    keep_blinks: keepBlinks !== false, ignored_overrides: [] };
  if (alphaQuality && !alphaSize &&
      (profile === "ultra" || profile === "speed"))
    eff.ignored_overrides.push("alpha_quality");
  else if (alphaQuality && !alphaSize) eff.alpha_size = 1024;
  else if (!alphaQuality && !alphaSize && profile === "quality")
    eff.alpha_size = 512;
  else if (alphaSize && !!alphaQuality !== (alphaSize >= 1024))
    eff.ignored_overrides.push("alpha_quality");
  if (alphaSize) eff.alpha_size = alphaSize;
  if (depthSize) eff.depth_size = depthSize;
  if (marigoldSteps) eff.marigold_steps = marigoldSteps;
  if (encodePreset) eff.encode_preset = encodePreset;
  eff.alpha_quality = eff.alpha_size >= 1024;
  return eff;
}
function renderEffectiveSettings(eff) {
  const el = $("gen-effective-settings");
  if (!el) return;
  const stepsRaw = $("gen-marigold-steps").value;
  if (!eff && (stepsRaw === "" ||
      !Number.isInteger(Number(stepsRaw)) ||
      Number(stepsRaw) < 0 || Number(stepsRaw) > 100)) {
    el.textContent = "Will run: fix Marigold steps — a whole " +
      "number 0-100 (0 = from speed profile).";
    return;
  }
  eff = eff || computeEffectiveSettings(
    $("gen-speed-profile").value, $("gen-alpha-quality").checked,
    Number($("gen-alpha-size").value),
    Number($("gen-depth-size").value), Number(stepsRaw),
    $("gen-encode-preset").value,
    $("gen-keep-blinks").checked);
  el.textContent = `Will run: alpha ${eff.alpha_size} ` +
    `(${$("gen-alpha-source").value} source) · depth ` +
    `${eff.depth_size} · steps ${eff.marigold_steps} · encode ` +
    `${eff.encode_preset} · keep-blinks ` +
    `${eff.keep_blinks === false ? "OFF" : "on"}` +
    ($("gen-settings-in-output-name").checked
      ? ` · folder suffix _amvfx_${eff.speed_profile}` +
        `_a${eff.alpha_size}_d${eff.depth_size}` : "") +
    (eff.max_width_cap && !Number($("gen-max-width").value)
      ? ` · width capped ${eff.max_width_cap}px` : "") +
    ((eff.ignored_overrides || []).length
      ? ` — ignored: ${eff.ignored_overrides.join(", ")} ` +
        `(set Alpha size 1024 explicitly to force it)` : "") + ".";
}
// The speed profile owns alpha size; sync the legacy checkbox for
// ALL profiles so what the UI shows is what runs. Quality ->
// Balanced used to leave the box checked, so Balanced silently
// ran alpha 1024 under a label promising 512. An explicit Alpha
// size wins over the profile default either way. (Manually
// re-checking the box afterwards is an explicit force: Balanced
// honours it at 1024, Ultra/Speed ignore it -- the Will run line
// says which.)
function syncAlphaQualityCheckbox() {
  const size = Number($("gen-alpha-size").value);
  $("gen-alpha-quality").checked = size
    ? size >= 1024
    : $("gen-speed-profile").value === "quality";
}
$("gen-speed-profile").addEventListener("change", () => {
  syncAlphaQualityCheckbox();
  renderEffectiveSettings();
  clearSuggestion();  // a manual pick supersedes the suggestion
});
$("gen-alpha-size").addEventListener("change", () => {
  syncAlphaQualityCheckbox();
  renderEffectiveSettings();
});
["gen-alpha-quality", "gen-depth-size", "gen-marigold-steps",
 "gen-encode-preset", "gen-keep-blinks",
 "gen-settings-in-output-name",
 "gen-max-width"].forEach((id) => {
  $(id).addEventListener("change", () => renderEffectiveSettings());
  $(id).addEventListener("input", () => renderEffectiveSettings());
});
renderEffectiveSettings();

// ---- Generate pass cards, speed compare, preflight checklist ----
// (bundle 10) Pass selection is real: explicit cards ride the
// generate + preflight payloads and persist in settings.passes;
// no explicit selection (null here, [] in settings) means the
// profile defaults and the payload omits passes entirely, so a
// lite->gpu profile switch still widens the default set instead
// of freezing lite's five passes.
const PASS_CARDS = [
  { id: "source", label: "Source", profile: "lite",
    desc: "Your original frames, copied into the job." },
  { id: "alpha", label: "Alpha", profile: "lite",
    desc: "Character matte — white is subject, black is not." },
  { id: "depth", label: "Depth", profile: "lite",
    desc: "Near/far map that drives shadows, fog and focus." },
  { id: "normal", label: "Normal", profile: "lite",
    desc: "Surface direction as RGB — the main relight input." },
  { id: "basecolor", label: "Base colour", profile: "gpu",
    desc: "Flat colour with the shading removed (Marigold)." },
  { id: "roughness", label: "Roughness", profile: "gpu",
    desc: "How rough each surface is — sharp vs soft specular." },
  { id: "metallic", label: "Metallic", profile: "gpu",
    desc: "Metal vs non-metal, for tinted reflections." },
  { id: "specular", label: "Specular", profile: "gpu",
    desc: "Highlight strength map for glossy relighting." },
  { id: "ao", label: "Ambient occlusion", profile: "lite",
    desc: "Contact shading in creases and under the chin/hair." },
];
const PASS_PROFILE_DEFAULTS = {
  lite: ["source", "alpha", "depth", "normal", "ao"],
  gpu: PASS_CARDS.map((c) => c.id) };
const GPU_ONLY_PASS_IDS = PASS_CARDS
  .filter((c) => c.profile === "gpu").map((c) => c.id);
let genPassSelection = null; // null = profile defaults
let genTimeEstimates = null; // preflight seconds per profile
function effectivePasses() {
  if (genPassSelection) return [...genPassSelection];
  const profile = ($("gen-profile") || {}).value || "lite";
  return [...(PASS_PROFILE_DEFAULTS[profile] ||
    PASS_PROFILE_DEFAULTS.lite)];
}
function passThumbSvg(id) {
  // Schematic only (the card caption says so): one silhouette,
  // filled the way each pass encodes it.
  const sil = (fill, extra) =>
    `<circle cx="60" cy="32" r="16" fill="${fill}"/>` +
    `<path d="M26 98 C29 68 43 54 60 54 C77 54 91 68 94 98 Z" ` +
    `fill="${fill}"/>${extra || ""}`;
  const grad = (stops, vertical) =>
    `<defs><linearGradient id="passg-${id}" x1="0" y1="0" ` +
    `x2="${vertical ? 0 : 1}" y2="${vertical ? 1 : 0}">` +
    stops.map(([o, c]) =>
      `<stop offset="${o}" stop-color="${c}"/>`).join("") +
    "</linearGradient></defs>";
  const bodies = {
    source: grad([[0, "#7ec8ff"], [1, "#ffe3b3"]], true) +
      `<rect width="120" height="100" fill="url(#passg-${id})"/>` +
      `<circle cx="96" cy="20" r="9" fill="#ffd166"/>` +
      sil("#ff7eb6"),
    alpha: `<defs><pattern id="passg-${id}" width="12" ` +
      `height="12" patternUnits="userSpaceOnUse">` +
      `<rect width="12" height="12" fill="#888"/>` +
      `<rect width="6" height="6" fill="#bbb"/>` +
      `<rect x="6" y="6" width="6" height="6" fill="#bbb"/>` +
      "</pattern></defs>" +
      `<rect width="120" height="100" fill="url(#passg-${id})"/>` +
      sil("#ffffff"),
    depth: grad([[0, "#ffffff"], [1, "#555555"]], true) +
      `<rect width="120" height="100" fill="#111"/>` +
      sil(`url(#passg-${id})`),
    normal: grad([[0, "#ff7eb6"], [0.5, "#7b9ff7"],
                  [1, "#6ee7a0"]]) +
      `<rect width="120" height="100" fill="#8080ff"/>` +
      sil(`url(#passg-${id})`),
    basecolor: `<rect width="120" height="100" fill="#f4e3c1"/>` +
      sil("#2a9d8f"),
    roughness: `<rect width="120" height="100" fill="#333"/>` +
      sil("#9a9a9a",
        `<circle cx="48" cy="70" r="4" fill="#c8c8c8"/>` +
        `<circle cx="72" cy="82" r="5" fill="#6a6a6a"/>` +
        `<circle cx="62" cy="30" r="3" fill="#c8c8c8"/>`),
    metallic: grad([[0, "#e8e8f0"], [0.5, "#5a5a6a"],
                    [1, "#d8d8e8"]]) +
      `<rect width="120" height="100" fill="#050505"/>` +
      sil(`url(#passg-${id})`),
    specular: `<rect width="120" height="100" fill="#181818"/>` +
      sil("#3a3a3a",
        `<ellipse cx="50" cy="26" rx="7" ry="4" fill="#fff"/>` +
        `<ellipse cx="44" cy="68" rx="10" ry="5" fill="#fff" ` +
        `opacity="0.85"/>`),
    ao: `<rect width="120" height="100" fill="#f2f2f2"/>` +
      `<ellipse cx="60" cy="97" rx="38" ry="7" fill="#222" ` +
      `opacity="0.55"/>` + sil("#cfcfcf"),
  };
  return `<svg viewBox="0 0 120 100" aria-hidden="true" ` +
    `focusable="false">${bodies[id] || bodies.source}</svg>`;
}
function renderPassCards() {
  const host = $("gen-pass-cards");
  if (!host) return;
  const chosen = new Set(effectivePasses());
  const profile = ($("gen-profile") || {}).value || "lite";
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  for (const card of PASS_CARDS) {
    const on = chosen.has(card.id);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "gen-pass-card" + (on ? " on" : "");
    btn.dataset.pass = card.id;
    btn.dataset.focusKey = "pass:" + card.id;
    btn.setAttribute("aria-pressed", String(on));
    btn.title = `${on ? "Drop" : "Add"} the ${card.label} pass`;
    btn.innerHTML =
      `<span class="gen-pass-thumb">${passThumbSvg(card.id)}</span>` +
      `<span class="gen-pass-head"><b>${esc(card.label)}</b>` +
      `<span class="pill${card.profile === "gpu" ? " warn" : ""}">` +
      `${card.profile === "gpu" ? "GPU" : "Lite"}</span>` +
      `<span class="gen-pass-check" aria-hidden="true">` +
      `${on ? "✓" : ""}</span></span>` +
      `<span class="gen-pass-desc">${esc(card.desc)}</span>`;
    btn.addEventListener("click", () => togglePassCard(card.id));
    host.appendChild(btn);
  }
  const list = effectivePasses();
  $("gen-pass-summary").textContent =
    `${list.length} pass${list.length === 1 ? "" : "es"} — ` +
    (genPassSelection
      ? `your selection: ${list.join(", ")}.`
      : `profile defaults (${profile}): ${list.join(", ")}.`);
  const defaultsBtn = $("gen-pass-defaults");
  if (defaultsBtn) defaultsBtn.disabled = !genPassSelection;
  const gpuPicked = list.filter((p) =>
    GPU_ONLY_PASS_IDS.includes(p));
  const missingCore = ["source", "alpha", "depth", "normal"]
    .filter((p) => !list.includes(p));
  const notes = [];
  if (profile === "lite" && gpuPicked.length)
    notes.push(`GPU pass${gpuPicked.length === 1 ? "" : "es"} ` +
      `${gpuPicked.join(", ")} selected on lite — this job ` +
      "switches to the GPU profile (Marigold intrinsics); your " +
      "standing profile stays lite.");
  if (missingCore.length)
    notes.push(`Without ${missingCore.join(", ")}, Anime ` +
      "Relight and Stage lose the inputs they shade from — " +
      "generate those passes for the full studio.");
  $("gen-pass-note").textContent = notes.join(" ");
  restoreFocusKey(host, focusKey);
}
function setPassSelectionFromSettings(list) {
  const valid = Array.isArray(list)
    ? list.filter((p) => PASS_CARDS.some((c) => c.id === p))
    : [];
  genPassSelection = valid.length ? [...new Set(valid)] : null;
  renderPassCards();
}
function togglePassCard(id) {
  const current = effectivePasses();
  let next = current.includes(id)
    ? current.filter((p) => p !== id)
    : PASS_CARDS.map((c) => c.id)
        .filter((p) => p === id || current.includes(p));
  if (!next.length) {
    $("gen-pass-note").textContent =
      "At least one pass must stay selected — a job with no " +
      "passes has nothing to relight.";
    return;
  }
  const profile = ($("gen-profile") || {}).value || "lite";
  const defaults = PASS_PROFILE_DEFAULTS[profile] || [];
  // Toggling back to exactly the defaults returns to following
  // the profile, so a later lite->gpu switch widens the set.
  genPassSelection =
    next.length === defaults.length &&
    next.every((p) => defaults.includes(p)) ? null : next;
  genTimeEstimates = null; // pass count changed the estimate
  renderPassCards();
  renderSpeedCompare();
  if (!genPreviewPath)
    renderPreflightChecklist({ phase: "empty",
      passes: effectivePasses(),
      profile: $("gen-profile").value });
  markPreflightStale();
  saveSettings({ passes: genPassSelection || [] })
    .catch((e) => {
      $("gen-pass-note").textContent =
        "Pass selection applies to the next generate but " +
        "could not be saved: " + e.message;
    });
  scheduleGenerateReprobe();
}
const SPEED_PROFILE_META = [
  ["ultra", "Ultra Fast", "Fastest preview; smallest models."],
  ["speed", "Speed", "Quick passes, still clean edges."],
  ["balanced", "Balanced", "The default quality/speed trade."],
  ["quality", "Quality", "1024 alpha, deepest depth, slow encode."],
];
function speedWorkIndex(profile) {
  // Defined index, not a time promise: alpha area + depth area
  // + Marigold steps, each normalised so Balanced = 1.0x.
  const p = SPEED_PROFILES[profile] || SPEED_PROFILES.balanced;
  return ((p.alpha_size / 512) ** 2 +
          (p.depth_size / 384) ** 2 +
          p.marigold_steps / 4) / 3;
}
function renderSpeedCompare() {
  const host = $("gen-speed-compare");
  if (!host) return;
  const selected = $("gen-speed-profile").value;
  const estimates = genTimeEstimates || {};
  const haveEstimates = SPEED_PROFILE_META
    .every(([id]) => Number(estimates[id]) > 0);
  const values = SPEED_PROFILE_META.map(([id]) =>
    haveEstimates ? Number(estimates[id]) : speedWorkIndex(id));
  const max = Math.max(...values, 0.001);
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  SPEED_PROFILE_META.forEach(([id, label, desc], i) => {
    const p = SPEED_PROFILES[id];
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "gen-speed-card" +
      (id === selected ? " on" : "");
    btn.dataset.speedProfile = id;
    btn.dataset.focusKey = "speed:" + id;
    btn.setAttribute("aria-pressed", String(id === selected));
    const metric = haveEstimates
      ? `~${Math.round(values[i])}s estimated`
      : `${values[i].toFixed(1)}× work`;
    btn.innerHTML =
      `<span class="gen-speed-head"><b>${esc(label)}</b>` +
      `<span class="gen-speed-metric">${esc(metric)}</span></span>` +
      `<span class="gen-speed-bar"><span style="width:` +
      `${Math.max(4, values[i] / max * 100)}%"></span></span>` +
      `<span class="gen-speed-spec">alpha ${p.alpha_size} · ` +
      `depth ${p.depth_size} · ${p.marigold_steps} step` +
      `${p.marigold_steps === 1 ? "" : "s"} · ` +
      `${esc(p.encode_preset)} encode` +
      `${p.max_width_cap ? ` · ≤${p.max_width_cap}px` : ""}</span>` +
      `<span class="gen-speed-desc">${esc(desc)}</span>`;
    btn.addEventListener("click", () => {
      if ($("gen-speed-profile").value === id) return;
      $("gen-speed-profile").value = id;
      $("gen-speed-profile")
        .dispatchEvent(new Event("change", { bubbles: true }));
    });
    host.appendChild(btn);
  });
  const overridden = Number($("gen-alpha-size").value) ||
    Number($("gen-depth-size").value) ||
    Number($("gen-marigold-steps").value) ||
    $("gen-encode-preset").value;
  $("gen-speed-compare-note").textContent = haveEstimates
    ? "Bars are the preflight time estimate for this clip and " +
      "pass selection (the selected profile includes your " +
      "overrides). Click a card to switch profile."
    : "Bars are a relative work index (alpha area + depth " +
      "area + Marigold steps, Balanced = 1.0×) — pick a clip " +
      "for a preflight time estimate. Click a card to switch." +
      (overridden
        ? " Your alpha/depth/steps/encode overrides apply on " +
          "top; the Will run line is the truth."
        : "");
  restoreFocusKey(host, focusKey);
}
function fmtBytes(n) {
  const v = Number(n);
  if (!Number.isFinite(v) || v < 0) return "";
  if (v >= 1e9) return (v / 1e9).toFixed(1) + " GB";
  if (v >= 1e6) return Math.round(v / 1e6) + " MB";
  if (v >= 1e3) return Math.round(v / 1e3) + " KB";
  return Math.round(v) + " B";
}
function preflightItems(state) {
  // Pure builder (node-tested): state -> [{status, text}] with
  // status ok|warn|error|pending|info. Only facts the probe
  // actually returned become ok items; everything else stays
  // pending instead of painting a green tick on a guess.
  const items = [];
  const passes = state.passes || [];
  const gpuPicked = passes.filter((p) =>
    GPU_ONLY_PASS_IDS.includes(p));
  const passItem = () => {
    if (!passes.length)
      return { status: "pending",
               text: "Passes: profile defaults" };
    return { status: "ok",
      text: `Passes: ${passes.join(", ")}` +
        (state.profile === "lite" && gpuPicked.length
          ? ` (job switches lite → gpu for ` +
            `${gpuPicked.join(", ")})` : "") };
  };
  if (state.phase === "empty") {
    items.push({ status: "pending",
      text: "Input: pick a clip or image to run preflight" });
    items.push(passItem());
    items.push({ status: "pending",
      text: "Output folder, disk space and device are checked " +
            "once an input is picked" });
    return items;
  }
  if (state.phase === "invalid" || state.phase === "error") {
    items.push({ status: "error",
      text: "Input/settings: " + state.message });
    items.push(passItem());
    items.push({ status: "pending",
      text: "Fix the above — preflight re-runs automatically" });
    return items;
  }
  if (state.phase === "unavailable") {
    items.push({ status: "warn",
      text: "Preflight could not run (" + state.message +
            ") — Generate re-checks before any model work" });
    items.push(passItem());
    return items;
  }
  const report = state.report || {};
  const info = report.info || {};
  const name = state.name || "input";
  const inputBits = [name];
  if (info.resolution)
    inputBits.push(info.resolution.join("×"));
  if (info.kind === "video" && info.fps)
    inputBits.push((Math.round(info.fps * 100) / 100) + " fps");
  if (info.frames_estimate)
    inputBits.push(info.frames_estimate + " frame" +
      (info.frames_estimate === 1 ? "" : "s") +
      (info.source_frames &&
       info.frames_estimate !== info.source_frames
        ? ` (trimmed from ${info.source_frames})` : ""));
  if (info.output_resolution && info.resolution &&
      info.output_resolution.join("x") !==
        info.resolution.join("x"))
    inputBits.push("output " + info.output_resolution.join("×"));
  const errors = report.errors || [];
  items.push({ status: errors.length ? "error" : "ok",
    text: "Input: " + inputBits.join(" · ") });
  items.push(passItem());
  const preview = info.output_preview || {};
  if (preview.output_dir)
    items.push({ status: "ok",
      text: "Output: " + preview.output_dir +
        ((preview.example_files || []).length
          ? " — e.g. " + preview.example_files[0] : "") });
  else
    items.push({ status: "pending",
      text: "Output: folder resolved by Generate" });
  const est = Number(info.output_estimate_bytes);
  const free = Number(info.disk_free_bytes);
  if (Number.isFinite(est) && est > 0)
    items.push({
      status: Number.isFinite(free) && free < est
        ? "warn" : "ok",
      text: `Disk: ~${fmtBytes(est)} peak estimated` +
        (Number.isFinite(free)
          ? `, ${fmtBytes(free)} free` : "") });
  const devices = info.devices || {};
  const onnx = devices.onnx || {}, torch = devices.torch || {};
  if (onnx.provider || torch.device)
    items.push({ status: "info",
      text: "Device: ONNX " + (onnx.provider || "?") +
        " (" + (onnx.device || "?") + ") · Marigold torch " +
        (torch.device || "?") });
  const mode = (preview.mode || state.outputMode || "");
  if (mode === "video") {
    if (info.ffmpeg_encoder_available === false)
      items.push({ status: "error",
        text: "FFmpeg: present but missing the " +
              (info.ffmpeg_encoder || "video") + " encoder" });
    else if (info.ffmpeg)
      items.push({ status: "ok",
        text: "FFmpeg: ready for video encode" });
    else
      items.push({ status: "warn",
        text: "FFmpeg: installs automatically before encoding" });
  } else if (mode)
    items.push({ status: "info",
      text: "FFmpeg: not needed for " + mode + " output" });
  const estimates = info.time_estimates || {};
  const chosen = info.speed_profile || state.speedProfile;
  if (Number(estimates[chosen]) > 0)
    items.push({ status: "info",
      text: `Time: ~${Math.round(estimates[chosen])}s ` +
            `estimated (${chosen})` });
  for (const e of errors)
    items.push({ status: "error", text: e });
  for (const w of report.warnings || [])
    items.push({ status: "warn", text: w });
  if (report.suggestion || info.suggestion) {
    const sug = report.suggestion || info.suggestion;
    items.push({ status: "info",
      text: "Suggested profile: " + sug.speed_profile +
            " (" + (sug.reason || "") + ")" });
  }
  if (!errors.length)
    items.push({ status: "ok",
      text: "Ready — Generate re-checks, then runs locally" });
  return items;
}
let genPreflightLastItems = null;
function renderPreflightChecklist(state) {
  const list = $("gen-preflight-list");
  if (!list) return;
  const items = preflightItems(state);
  genPreflightLastItems = items;
  const icons = { ok: "✓", warn: "⚠", error: "✕",
                  pending: "○", info: "ℹ" };
  list.innerHTML = items.map((item) =>
    `<li class="gen-preflight-${item.status}">` +
    `<span aria-hidden="true">${icons[item.status] || "○"}</span>` +
    `<span>${esc(item.text)}</span></li>`).join("");
}
function markPreflightStale() {
  // A control that feeds the request changed: the old green
  // ticks describe the previous request until the re-probe
  // lands, so say so instead of leaving them standing.
  const list = $("gen-preflight-list");
  if (!list || !genPreviewPath) return;
  const first = list.querySelector("li");
  if (first && first.dataset.stale) return;
  const li = document.createElement("li");
  li.className = "gen-preflight-info";
  li.dataset.stale = "1";
  li.innerHTML = "<span aria-hidden=\"true\">ℹ</span>" +
    "<span>Settings changed — re-checking preflight…</span>";
  list.prepend(li);
}
renderPassCards();
renderSpeedCompare();
renderPreflightChecklist({ phase: "empty",
  passes: effectivePasses(),
  profile: ($("gen-profile") || {}).value || "lite" });
$("gen-pass-defaults").addEventListener("click", () => {
  if (!genPassSelection) return;
  genPassSelection = null;
  genTimeEstimates = null;
  renderPassCards();
  renderSpeedCompare();
  if (!genPreviewPath)
    renderPreflightChecklist({ phase: "empty",
      passes: effectivePasses(),
      profile: $("gen-profile").value });
  markPreflightStale();
  saveSettings({ passes: [] }).catch(() => {});
  scheduleGenerateReprobe();
});
$("gen-profile").addEventListener("change", () => {
  genTimeEstimates = null;
  renderPassCards();
  renderSpeedCompare();
  if (!genPreviewPath)
    renderPreflightChecklist({ phase: "empty",
      passes: effectivePasses(),
      profile: $("gen-profile").value });
  markPreflightStale();
});
$("gen-speed-profile").addEventListener("change", () => {
  renderSpeedCompare();
  markPreflightStale();
});
["gen-alpha-size", "gen-depth-size", "gen-marigold-steps",
 "gen-encode-preset"].forEach((id) =>
  $(id).addEventListener("change", renderSpeedCompare));
function renderDeviceHint() {
  const d = state.devices;
  if (!d) return;
  const onnx = d.onnx || {}, torch = d.torch || {};
  $("gen-device-hint").textContent =
    `Detected: ONNX depth/alpha on ${onnx.provider || "?"} ` +
    `(${onnx.device || "?"}, ${onnx.precision || "fp32"})` +
    (onnx.provider_preference && onnx.provider_preference !== "auto"
      ? ` · preference ${onnx.provider_preference}` : "") +
    ` · Marigold torch on ${torch.device || "?"}` +
    (onnx.fallback_reason ? ` — ${onnx.fallback_reason}` : "") +
    (onnx.precision_fallback_reason
      ? ` — ${onnx.precision_fallback_reason}` : "");
}
$("gen-pick").addEventListener("click", async () => {
  if (!window.amvfx) return;
  const picked = await window.amvfx.pickFile();
  if (picked) {
    $("gen-input").value = picked;
    // Programmatic set fires no input/change, so a browsed still
    // kept Video armed (typing the same path forced sequence).
    enforceFormatForInput();
    previewChosenClip(picked);
  }
});
// ---- output module: exclusive primary, container->codec matrix ----
const OM_CODECS = { mp4: ["h264", "h265"], mov: ["h264", "h265", "prores"],
  mkv: ["h264", "h265", "vp9"], webm: ["vp9"] };
function renderOutputModule() {
  const mode = $("gen-output-mode").value;
  document.querySelectorAll("[data-om]").forEach((el) => {
    el.hidden = el.dataset.om !== mode;
  });
  $("gen-exr-companion").disabled = mode === "exr";
  const container = $("gen-container").value;
  [...$("gen-codec").options].forEach((o) => {
    o.disabled = !OM_CODECS[container].includes(o.value);
  });
  if (!OM_CODECS[container].includes($("gen-codec").value))
    $("gen-codec").value = OM_CODECS[container][0];
  const codec = $("gen-codec").value;
  $("gen-crf").disabled = codec === "prores";
  const ext = { png: "png", jpeg: "jpg", tiff: "tif" }[$("gen-imgfmt").value];
  let files = mode === "sequence" ? `<pass>/frame_0000.${ext} … per pass`
    : mode === "video" ? `<pass>.${container} per pass (no sequence folders left behind)`
    : "exr/frame_0000.exr (multi-layer, all passes)";
  if (mode !== "exr" && $("gen-exr-companion").checked)
    files += " + exr/frame_0000.exr companion";
  let warn = "";
  if (mode === "sequence" && $("gen-imgfmt").value === "jpeg")
    warn = " JPEG is lossy with no alpha — unsuitable for data passes (depth/normal/alpha); use PNG/TIFF.";
  if (mode === "video" && codec === "prores")
    warn = " ProRes quality is fixed by profile; CRF does not apply. No alpha channel — alpha pass is a grayscale movie.";
  else if (mode === "video")
    warn = " No alpha channel in this codec — alpha pass is a grayscale movie.";
  if (mode === "video")
    warn += " Still images force a sequence; video mode needs a video input.";
  $("gen-om-hint").textContent = `Will produce: ${files}, contact_sheet.png (pass monitor), manifest.json.${warn}`;
  if (typeof syncFormatOptions === "function")
    syncFormatOptions("gen");
}
["gen-output-mode", "gen-exr-companion", "gen-imgfmt", "gen-container",
 "gen-codec"].forEach((id) =>
  $(id).addEventListener("change", renderOutputModule));
renderOutputModule();
// CRF is a whole number 0-51 in the pipeline/API.  A bare range
// check let 18.5 through the desktop, settings silently truncated
// it to 18, and Generate/Relight then failed at the API instead.
function isWholeCrf(raw) {
  return raw !== "" && Number.isInteger(Number(raw)) &&
    Number(raw) >= 0 && Number(raw) <= 51;
}
// Trim/max-width fields: empty is NOT 0. Number("") === 0 would
// silently mean "whole clip / source width" when the user merely
// cleared the box, so refuse empty/non-integer/out-of-range here
// and let the backend re-validate the same rules.
function readGenerateRange() {
  const fields = [["gen-start", "Trim start", 1000000000],
    ["gen-end", "Trim end", 1000000000],
    ["gen-max-width", "Max width", 16384]];
  const out = {};
  for (const [id, label, hi] of fields) {
    const raw = $(id).value;
    if (raw === "" || !Number.isInteger(Number(raw)) ||
        Number(raw) < 0 || Number(raw) > hi)
      return { error: `${label} must be a whole number 0-${hi} ` +
        `(0 = ${id === "gen-max-width" ? "source width" :
          id === "gen-end" ? "to the end" : "first frame"}) — ` +
        "fix it before generating." };
    out[id] = Number(raw);
  }
  if (out["gen-end"] && out["gen-end"] <= out["gen-start"])
    return { error: `Trim end (${out["gen-end"]}) must be greater ` +
      `than trim start (${out["gen-start"]}), or 0 for "to the end".` };
  return { start: out["gen-start"], end: out["gen-end"],
    maxWidth: out["gen-max-width"] };
}
function generateSettingsPatch() {
  return { profile: $("gen-profile").value,
    device: $("gen-device").value,
    onnx_provider: $("gen-onnx-provider").value,
    onnx_fp16: $("gen-onnx-fp16").checked,
    alpha_quality: $("gen-alpha-quality").checked,
    speed_profile: $("gen-speed-profile").value,
    alpha_size: Number($("gen-alpha-size").value),
    depth_size: Number($("gen-depth-size").value),
    depth_polarity: $("gen-depth-polarity").value,
    alpha_source: $("gen-alpha-source").value,
    marigold_steps: Number($("gen-marigold-steps").value),
    encode_preset: $("gen-encode-preset").value,
    keep_blinks: $("gen-keep-blinks").checked,
    settings_in_output_name:
      $("gen-settings-in-output-name").checked,
    collision_policy: $("gen-collision").value,
    resume: $("gen-resume").checked,
    output_mode: $("gen-output-mode").value,
    // Persist BOTH sides (all fields, so switching format keeps
    // the other format's options); the Relight side is lenient
    // here so a half-typed Relight field cannot block a Generate
    // settings save -- it is named when Relight itself saves.
    output_options: { gen: collectOutputOptions("gen", true),
                      rel: collectOutputOptions("rel", true, true) },
    exr_companion: $("gen-exr-companion").checked,
    image_format: $("gen-imgfmt").value,
    video_container: $("gen-container").value,
    video_codec: $("gen-codec").value,
    video_crf: Number($("gen-crf").value),
    export_fps: Number($("gen-fps").value),
    max_width: Number($("gen-max-width").value),
    passes: genPassSelection ? [...genPassSelection] : [] };
}
["gen-profile", "gen-device", "gen-onnx-provider", "gen-onnx-fp16",
 "gen-alpha-quality", "gen-speed-profile",
 "gen-alpha-size", "gen-depth-size", "gen-depth-polarity",
 "gen-alpha-source",
 "gen-marigold-steps",
 "gen-encode-preset", "gen-keep-blinks",
 "gen-settings-in-output-name", "gen-collision",
 "gen-resume", "gen-output-mode", "gen-exr-companion", "gen-imgfmt",
 "gen-container", "gen-codec", "gen-crf", "gen-fps",
 "gen-max-width"].forEach((id) =>
  $(id).addEventListener("change", () => {
    // Persist immediately (not only on Generate) so closing the
    // app after dialling in the Output Module keeps the choices.
    // An empty/out-of-range CRF is not saved: Number("") is 0,
    // which would silently store lossless.
    const crf = $("gen-crf").value, fps = $("gen-fps").value;
    const range = readGenerateRange();
    if (!isWholeCrf(crf) ||
        fps === "" || !(Number(fps) >= 0 && Number(fps) <= 240) ||
        range.error) {
      $("gen-settings-note").textContent =
        "Quality (CRF) must be a whole number 0-51, " +
        "Export FPS 0-240 (fractions like 23.976 are fine) and " +
        "Max width a whole number 0-16384 — " +
        "that change was not saved.";
      return;
    }
    let patch;
    try { patch = generateSettingsPatch(); }
    catch (e) {
      $("gen-settings-note").textContent = e.message +
        " That change was not saved.";
      return;
    }
    saveSettings(patch).catch((e) => {
      $("gen-settings-note").textContent =
        "Could not save Generate settings: " + e.message;
    });
  }));
function renderSettingsNote() {
  const s = state.settings || {};
  const mode = s.output_mode || "sequence";
  const detail = mode === "video"
    ? `${(s.video_container || "mp4").toUpperCase()}/` +
      `${s.video_codec || "h264"} · CRF ${s.video_crf ?? 18} · ` +
      `FPS ${s.export_fps ? s.export_fps : "source"}`
    : mode === "exr" ? "multi-layer EXR"
    : `${(s.image_format || "png").toUpperCase()} sequence`;
  const warnings = state.settings_warnings || [];
  // Effective alpha, not the raw legacy checkbox: balanced with a
  // stale checked box runs 1024, ultra with one runs 512 -- the
  // note must say the size that will actually run.
  const effAlpha = computeEffectiveSettings(
    s.speed_profile || "balanced", !!s.alpha_quality,
    Number(s.alpha_size) || 0, Number(s.depth_size) || 0,
    Number(s.marigold_steps) || 0,
    s.encode_preset || "").alpha_size;
  $("gen-settings-note").textContent =
    `Restored Generate settings: ${s.profile || "lite"} profile · ` +
    `device ${s.device || "auto"} · alpha ${effAlpha} · ` +
    `${mode} · ${detail}` +
    (s.max_width ? ` · max width ${s.max_width}px` : "") +
    (s.exr_companion && mode !== "exr" ? " · + EXR companion" : "") +
    (Array.isArray(s.passes) && s.passes.length
      ? ` · passes ${s.passes.join(", ")}`
      : " · profile-default passes") +
    (warnings.length
      ? `. Settings repaired on load: ${warnings.join("; ")}` : ".");
}
// The preset thumbnails under Generate belong to one input. When the
// input moves on they must go too, or they read as previews of the
// new clip (and clicking one relights the old job).
let genResultInput = null;
function invalidateGenerateResult(nextInput) {
  if (genResultInput === null) return false;
  if ((nextInput || "").trim() === genResultInput) return false;
  genResultInput = null;
  $("gen-previews").innerHTML = "";
  return true;
}

// One payload builder for Generate + the batch queue, so a queued
// clip snapshots exactly what Generate would send right now
// (per-clip settings), never a second hand-copied field list.
function generatePayload(input) {
  const crfRaw = $("gen-crf").value, fpsRaw = $("gen-fps").value;
  if (!isWholeCrf(crfRaw))
    throw new Error("Quality (CRF) must be a whole number 0-51 " +
      "(0 = lossless, 18 is the default) — fix it first.");
  if (fpsRaw === "" ||
      !(Number(fpsRaw) >= 0 && Number(fpsRaw) <= 240))
    throw new Error("Export FPS must be 0-240 (0 = source fps).");
  const range = readGenerateRange();
  if (range.error) throw new Error(range.error);
  if (!input)
    throw new Error("pick an image or video first " +
      "(Browse… or drop a file).");
  collectOutputOptions("gen");  // throws naming the bad field
  return {
    input: input, profile: $("gen-profile").value,
    ...(genPassSelection
      ? { passes: [...genPassSelection] } : {}),
    device: $("gen-device").value,
    onnx_provider: $("gen-onnx-provider").value,
    onnx_fp16: $("gen-onnx-fp16").checked,
    alpha_quality: $("gen-alpha-quality").checked,
    speed_profile: $("gen-speed-profile").value,
    alpha_size: Number($("gen-alpha-size").value),
    depth_size: Number($("gen-depth-size").value),
    depth_polarity: $("gen-depth-polarity").value,
    alpha_source: $("gen-alpha-source").value,
    marigold_steps: Number($("gen-marigold-steps").value),
    encode_preset: $("gen-encode-preset").value,
    keep_blinks: $("gen-keep-blinks").checked,
    settings_in_output_name:
      $("gen-settings-in-output-name").checked,
    output_mode: $("gen-output-mode").value,
    output_options: collectOutputOptions("gen"),
    exr_companion: $("gen-exr-companion").checked,
    image_format: $("gen-imgfmt").value,
    video_container: $("gen-container").value,
    video_codec: $("gen-codec").value,
    video_crf: Number($("gen-crf").value),
    export_fps: Number($("gen-fps").value),
    start_frame: range.start,
    end_frame: range.end,
    max_width: range.maxWidth,
    collision_policy: $("gen-collision").value,
    resume: $("gen-resume").checked };
}
function queueClipSummary(payload) {
  const name = String(payload.input || "")
    .split(/[\\/]/).filter(Boolean).pop() || payload.input;
  const bits = [payload.profile, payload.speed_profile,
    payload.output_mode === "video"
      ? `${payload.video_container}/${payload.video_codec}`
      : payload.output_mode,
    payload.passes && payload.passes.length
      ? payload.passes.join("+") : "profile passes"];
  if (payload.start_frame || payload.end_frame)
    bits.push(`frames ${payload.start_frame || 0}–` +
      `${payload.end_frame || "end"}`);
  if (payload.max_width) bits.push(`≤${payload.max_width}px`);
  return { name, summary: bits.join(" · ") };
}
$("gen-run").addEventListener("click", async () => {
  // A pending typed-input preview (600ms debounce) firing after
  // this click repainted "Previewing X." over the error below.
  clearTimeout(genInputTimer);
  // Empty CRF: Number("") === 0 would silently generate lossless.
  const crfRaw = $("gen-crf").value, fpsRaw = $("gen-fps").value;
  if (!isWholeCrf(crfRaw)) {
    $("gen-status").textContent =
      "Error: Quality (CRF) must be a whole number 0-51 " +
      "(0 = lossless, 18 is " +
      "the default) — fix it before generating.";
    return;
  }
  if (fpsRaw === "" || !(Number(fpsRaw) >= 0 && Number(fpsRaw) <= 240)) {
    $("gen-status").textContent =
      "Error: Export FPS must be 0-240 (0 = source fps) — " +
      "fix it before generating.";
    return;
  }
  const range = readGenerateRange();
  if (range.error) {
    $("gen-status").textContent = "Error: " + range.error;
    return;
  }
  const input = $("gen-input").value.trim();
  if (!input) {
    genResultInput = null;
    $("gen-previews").innerHTML = "";
    clearContactSheet();
    $("gen-status").textContent =
      "Error: pick an image or video first (Browse… or drop a file).";
    return;
  }
  // Format Options ride the Generate payload (they used to be
  // collected only for the settings patch, so the render ignored
  // them); an invalid relevant field is named here, not by a
  // backend failure after the models load.
  try { collectOutputOptions("gen"); }
  catch (e) {
    $("gen-status").textContent = "Error: " + e.message;
    return;
  }
  $("gen-run").disabled = true;
  genResultInput = null;
  $("gen-previews").innerHTML = ""; // old job's thumbs are not this run's
  clearContactSheet(); // nor is its pass-monitor sheet
  $("gen-status").textContent =
    "Generating passes locally for " + input.split(/[\\/]/).pop() + "…";
  try {
    const r = await runJob("generate",
      generatePayload(input), "gen-progress");
    if (r.error) throw new Error(r.error);
    if (Array.isArray(r.history)) {
      state.history = r.history; renderHistory(r.history);
    }
    if ($("gen-input").value.trim() !== input) {
      // The job is real and in Recent jobs, but painting its
      // previews (or pointing Relight at it) over the input now on
      // screen would attribute them to the wrong clip.
      $("gen-status").textContent =
        `Done: ${r.job_dir} — but the input changed while generating, ` +
        "so its previews were not shown. Open it from Recent jobs below.";
      return;
    }
    genResultInput = input;
    $("rel-job").value = r.job_dir;
    appliedLastJobDir = r.job_dir;
    $("gen-status").textContent = (r.manifest && r.manifest.resumed
      ? `Reused completed job: ${r.job_dir} (${r.manifest.resume_reason || "identical settings"}) — presets below are rendered on YOUR clip.`
      : `Done: ${r.job_dir} — presets below are rendered on YOUR clip.`) +
      (r.hold_report && Number(r.hold_report.count) > 0
        ? ` ${r.hold_report.count}/${r.hold_report.frames} held ` +
          `frames reused (threshold ${r.hold_report.threshold}).`
        : "") +
      (r.depth_convention
        ? ` Depth: ${r.depth_convention}.` : "") +
      (r.alpha_source_effective === "input"
        ? " Alpha: embedded input alpha passthrough (no model)."
        : r.alpha_source_effective === "chroma"
          ? " Alpha: chroma key." : "") +
      (Array.isArray(r.scene_cuts) && r.scene_cuts.length
        ? ` ${r.scene_cuts.length} scene cut(s) at frame(s) ` +
          `${r.scene_cuts.slice(0, 12).join(", ")}.` : "") +
      ((r.warnings || []).length
        ? ` ⚠ ${r.warnings.join("; ")}` : "");
    renderContactSheet(r);
    renderThumbs($("gen-previews"), r.preset_previews, (p) => {
      goto("relight"); renderRelight(p.preset);
    });
    loadRelightSequence();
  } catch (e) {
    genResultInput = null;
    $("gen-previews").innerHTML = "";
    clearContactSheet();
    $("gen-status").textContent = "Error: " + e.message;
  } finally { $("gen-run").disabled = false; }
});

// ---- Generate batch queue (bundle 16) ---------------------------
// Several clips, each with its own settings snapshot taken by
// generatePayload() at queue time. Editing a queued clip loads
// its snapshot back into the form; Update re-snapshots it. Runs
// are sequential through the same runJob progress bar, with a
// per-row bar mirroring measured progress and an overall bar
// across the queue. A failed clip is named and the queue carries
// on; cancelling the running clip stops the queue (the remaining
// clips stay queued, never silently dropped).
let genQueue = [], genQueueSeq = 0, genQueueEditingId = "";
let genQueueRunning = false;
function genQueueStatus(msg) {
  const el = $("gen-queue-status");
  if (el) el.textContent = msg;
}
function renderGenQueue() {
  const list = $("gen-queue-list");
  if (!list) return;
  const focusKey = captureFocusKey(list);
  const counts = { queued: 0, running: 0, done: 0, error: 0,
                   cancelled: 0 };
  genQueue.forEach((item) => { counts[item.status]++; });
  $("gen-queue-count").textContent = genQueue.length
    ? `${genQueue.length} clip(s) · ${counts.queued} queued` +
      (counts.done ? ` · ${counts.done} done` : "") +
      (counts.error ? ` · ${counts.error} failed` : "")
    : "";
  $("gen-queue-run").disabled =
    genQueueRunning || !counts.queued;
  $("gen-queue-run").textContent = genQueueRunning
    ? "Queue running…" : "Run queue";
  $("gen-queue-clear").disabled = genQueueRunning ||
    !(counts.done || counts.error || counts.cancelled);
  $("gen-queue-add").textContent = genQueueEditingId
    ? "Update queued clip" : "Add clip to batch queue";
  list.innerHTML = "";
  if (!genQueue.length) {
    list.innerHTML = "<p class='hint'>No clips queued — pick a " +
      "clip, set its passes/profile/output, Add clip to batch " +
      "queue, then repeat for the next clip.</p>";
    restoreFocusKey(list, focusKey);
    return;
  }
  genQueue.forEach((item, idx) => {
    const { name: clipName, summary } = queueClipSummary(item.payload);
    const row = document.createElement("div");
    row.className = "gen-queue-row gen-queue-" + item.status +
      (item.id === genQueueEditingId ? " editing" : "");
    row.setAttribute("role", "listitem");
    row.dataset.queueId = item.id;
    const head = document.createElement("div");
    head.className = "gen-queue-row-head";
    head.innerHTML =
      `<span class="gen-queue-pos">${idx + 1}</span>` +
      `<span class="gen-queue-name">${esc(clipName)}</span>` +
      `<span class="gen-queue-state">${esc(item.status)}` +
      `${item.status === "running"
        ? " " + item.percent + "%" : ""}</span>`;
    const meta = document.createElement("p");
    meta.className = "hint gen-queue-meta";
    meta.textContent = summary +
      (item.note ? " — " + item.note : "");
    const bar = document.createElement("div");
    bar.className = "gen-queue-bar";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-label", "Progress for " + clipName);
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-valuenow",
      String(item.status === "done" ? 100 : item.percent || 0));
    bar.innerHTML = `<div class="gen-queue-fill" ` +
      `style="width:${item.status === "done"
        ? 100 : item.percent || 0}%"></div>`;
    const actions = document.createElement("div");
    actions.className = "row gen-queue-actions";
    const mk = (label, title, fn, disabled) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label; b.title = title;
      b.disabled = !!disabled;
      b.dataset.focusKey = `queue:${item.id}:${label}`;
      b.setAttribute("aria-label", `${label} ${clipName}`);
      b.addEventListener("click", fn);
      actions.appendChild(b);
    };
    const busy = genQueueRunning || item.status === "running";
    mk("Edit", "Load this clip's settings into the form above",
       () => editQueuedClip(item.id), busy);
    mk("↑", "Move earlier in the queue",
       () => moveQueuedClip(item.id, -1), busy || idx === 0);
    mk("↓", "Move later in the queue",
       () => moveQueuedClip(item.id, 1),
       busy || idx === genQueue.length - 1);
    mk("Remove", "Remove from the queue",
       () => removeQueuedClip(item.id), busy);
    row.append(head, meta, bar, actions);
    list.appendChild(row);
  });
  restoreFocusKey(list, focusKey);
}
function addQueuedClip() {
  let payload;
  try {
    payload = generatePayload($("gen-input").value.trim());
  } catch (e) {
    genQueueStatus("Not queued: " + e.message);
    return null;
  }
  const key = JSON.stringify(payload);
  if (genQueueEditingId) {
    const item = genQueue.find((q) => q.id === genQueueEditingId);
    if (item) {
      item.payload = payload;
      if (item.status !== "queued") {
        item.status = "queued"; item.percent = 0; item.note = "";
      }
      genQueueStatus(`Updated queued clip ` +
        `“${queueClipSummary(payload).name}” with the current ` +
        "settings.");
      genQueueEditingId = "";
      renderGenQueue();
      return item;
    }
    genQueueEditingId = "";
  }
  const dupe = genQueue.find((q) => q.status === "queued" &&
    JSON.stringify(q.payload) === key);
  if (dupe) {
    genQueueStatus("Already queued with identical settings — " +
      "change a setting (or the clip) to queue it again.");
    return null;
  }
  const item = { id: "q" + (++genQueueSeq), payload,
                 status: "queued", percent: 0, note: "" };
  genQueue.push(item);
  renderGenQueue();
  genQueueStatus(`Queued “${queueClipSummary(payload).name}” ` +
    `(${genQueue.filter((q) => q.status === "queued").length} ` +
    "waiting). Pick the next clip, or Run queue.");
  return item;
}
function applyPayloadToGenerateForm(payload) {
  const set = (id, v) => {
    const el = $(id);
    if (el && v !== undefined) el.value = v;
  };
  const check = (id, v) => {
    const el = $(id);
    if (el && v !== undefined) el.checked = !!v;
  };
  set("gen-input", payload.input);
  set("gen-profile", payload.profile);
  set("gen-device", payload.device);
  set("gen-onnx-provider", payload.onnx_provider);
  check("gen-onnx-fp16", payload.onnx_fp16);
  check("gen-alpha-quality", payload.alpha_quality);
  set("gen-speed-profile", payload.speed_profile);
  set("gen-alpha-size", payload.alpha_size);
  set("gen-depth-size", payload.depth_size);
  set("gen-depth-polarity", payload.depth_polarity);
  set("gen-alpha-source", payload.alpha_source);
  set("gen-marigold-steps", payload.marigold_steps);
  set("gen-encode-preset", payload.encode_preset);
  check("gen-keep-blinks", payload.keep_blinks);
  check("gen-settings-in-output-name",
        payload.settings_in_output_name);
  set("gen-output-mode", payload.output_mode);
  check("gen-exr-companion", payload.exr_companion);
  set("gen-imgfmt", payload.image_format);
  set("gen-container", payload.video_container);
  set("gen-codec", payload.video_codec);
  set("gen-crf", payload.video_crf);
  set("gen-fps", payload.export_fps);
  set("gen-start", payload.start_frame || 0);
  set("gen-end", payload.end_frame || 0);
  set("gen-max-width", payload.max_width || 0);
  set("gen-collision", payload.collision_policy);
  check("gen-resume", payload.resume);
  genPassSelection = payload.passes && payload.passes.length
    ? [...payload.passes] : null;
  if (payload.output_options)
    restoreFormatOptions("gen", payload.output_options);
  renderPassCards();
  if (typeof renderOutputModule === "function")
    renderOutputModule();
  enforceFormatForInput();
  $("gen-input").dispatchEvent(new Event("change"));
}
function editQueuedClip(id) {
  const item = genQueue.find((q) => q.id === id);
  if (!item || genQueueRunning) return;
  genQueueEditingId = id;
  applyPayloadToGenerateForm(item.payload);
  renderGenQueue();
  genQueueStatus(`Editing queued clip ` +
    `“${queueClipSummary(item.payload).name}” — change any ` +
    "setting above, then Update queued clip.");
  $("gen-input").scrollIntoView({ block: "center" });
}
function moveQueuedClip(id, delta) {
  const idx = genQueue.findIndex((q) => q.id === id);
  const next = idx + delta;
  if (idx < 0 || next < 0 || next >= genQueue.length) return;
  [genQueue[idx], genQueue[next]] =
    [genQueue[next], genQueue[idx]];
  renderGenQueue();
}
function removeQueuedClip(id) {
  const item = genQueue.find((q) => q.id === id);
  genQueue = genQueue.filter((q) => q.id !== id);
  if (genQueueEditingId === id) genQueueEditingId = "";
  renderGenQueue();
  if (item) genQueueStatus(
    `Removed “${queueClipSummary(item.payload).name}” ` +
    "from the queue.");
}
async function runGenQueue() {
  if (genQueueRunning) return;
  const waiting = genQueue.filter((q) => q.status === "queued");
  if (!waiting.length) {
    genQueueStatus("Nothing queued to run.");
    return;
  }
  genQueueRunning = true;
  genQueueEditingId = "";
  $("gen-run").disabled = true;
  const overall = $("gen-queue-progress");
  overall.hidden = false;
  const total = waiting.length;
  let finished = 0, failed = 0, stopped = false;
  const paintOverall = (itemPercent, label) => {
    const pct = Math.round(
      (finished + (itemPercent || 0) / 100) / total * 100);
    overall.querySelector(".progress-fill").style.width =
      pct + "%";
    overall.querySelector(".progress-pct").textContent =
      pct + "%";
    overall.querySelector(".progress-stage").textContent = label;
    overall.setAttribute("aria-valuenow", String(pct));
  };
  renderGenQueue();
  for (const item of waiting) {
    if (item.status !== "queued") continue;
    const { name: clipName } = queueClipSummary(item.payload);
    item.status = "running"; item.percent = 0; item.note = "";
    renderGenQueue();
    paintOverall(0, `Clip ${finished + 1} of ${total}: ${clipName}`);
    genQueueStatus(`Generating ${clipName} ` +
      `(clip ${finished + 1} of ${total})…`);
    try {
      const r = await runJob("generate", item.payload,
        "gen-progress", (percent, stage) => {
          item.percent = percent;
          paintOverall(percent,
            `Clip ${finished + 1} of ${total}: ${clipName}` +
            (stage ? " — " + stage : ""));
          const row = document.querySelector(
            `[data-queue-id="${item.id}"] .gen-queue-fill`);
          if (row) row.style.width = percent + "%";
          const state = document.querySelector(
            `[data-queue-id="${item.id}"] .gen-queue-state`);
          if (state) state.textContent =
            `running ${percent}%`;
        });
      if (r.error) throw new Error(r.error);
      item.status = "done"; item.percent = 100;
      item.note = r.job_dir || "done";
      if (Array.isArray(r.history)) {
        state.history = r.history; renderHistory(r.history);
      }
    } catch (e) {
      const cancelled = /cancel/i.test(e.message || "");
      item.status = cancelled ? "cancelled" : "error";
      item.note = e.message;
      if (cancelled) stopped = true; else failed++;
    }
    finished++;
    renderGenQueue();
    if (stopped) break;
  }
  genQueueRunning = false;
  $("gen-run").disabled = false;
  paintOverall(0, stopped
    ? "Queue stopped — remaining clips stay queued"
    : `Queue finished: ${total - failed} done` +
      (failed ? `, ${failed} failed (named on their rows)` : ""));
  // Overall bar reflects completed clips, not the last item.
  const donePct = Math.round(finished / total * 100);
  overall.querySelector(".progress-fill").style.width =
    donePct + "%";
  overall.querySelector(".progress-pct").textContent =
    donePct + "%";
  overall.setAttribute("aria-valuenow", String(donePct));
  renderGenQueue();
  genQueueStatus(stopped
    ? "Queue stopped after the cancelled clip — the rest " +
      "stay queued for Run queue."
    : `Batch queue finished: ${total - failed} of ${total} ` +
      "clip(s) generated" +
      (failed ? `, ${failed} failed — see their rows.` : "."));
  showToast(stopped ? "Batch queue stopped"
    : `Batch queue finished: ${total - failed}/${total} done`,
    failed || stopped ? "warning" : "success",
    { actionLabel: "View", onAction: () => goto("generate") });
}
$("gen-queue-add").addEventListener("click", addQueuedClip);
$("gen-queue-run").addEventListener("click", runGenQueue);
$("gen-queue-clear").addEventListener("click", () => {
  genQueue = genQueue.filter((q) => q.status === "queued" ||
    q.status === "running");
  renderGenQueue();
  genQueueStatus("Cleared finished queue rows.");
});
renderGenQueue();

// ---- relight ----
$("rel-pick").addEventListener("click", async () => {
  if (!window.amvfx) return;
  const picked = await window.amvfx.pickFolder();
  if (picked) { $("rel-job").value = picked; loadRelightSequence(); }
});
// Relight render/preview jobs share one progress bar; without a busy
// guard a second click (Render, Save preset, a preset thumbnail, the
// preset list) hit runJob's "already running" throw and painted it
// as an Error over the job still running. And neither path checked
// the job field on completion, so switching jobs mid-render painted
// the old job's result/thumbnails over the new clip (Generate and
// Stage & Looks already guard both). Snapshot + busy-disable here.
let relJobBusy = false;
function setRelJobBusy(busy) {
  relJobBusy = busy;
  ["rel-render", "rel-save-custom", "rel-previews-btn"].forEach((id) => {
    const el = $(id); if (el) el.disabled = busy;
  });
  document.querySelectorAll("#rel-previews button")
    .forEach((b) => { b.disabled = busy; });
}
function relJobBusyNote() {
  $("rel-status").textContent =
    "A relight job is already running — wait for it to finish " +
    "(or Cancel it) before starting another.";
}
async function loadPresetPreviews() {
  if (relJobBusy) { relJobBusyNote(); return; }
  const job = $("rel-job").value.trim();
  if (!job) {
    $("rel-status").textContent =
      "Error: pick a generated AMVFX job folder first — preset " +
      "previews render on that job's clip.";
    return;
  }
  setRelJobBusy(true);
  try {
    $("rel-status").textContent = "Rendering presets on your clip…";
    const r = await runJob("preset-previews",
      { job_dir: job }, "rel-progress")
      .catch((e) => ({ error: e.message }));
    if ($("rel-job").value.trim() !== job) {
      $("rel-status").textContent =
        `Preset previews for ${job} finished, but the job changed ` +
        "while rendering, so they were not shown.";
      return;
    }
    if (r.error) { $("rel-status").textContent = "Error: " + r.error; return; }
    $("rel-status").textContent =
      "Click a look to apply it to the sliders + live preview " +
      "(Render exports it). That's your clip.";
    await renderThumbs($("rel-previews"), r.preset_previews,
      (p) => applyLookPreset(p.preset));
    setLooksStatus("Previews rendered on your clip — click a " +
      "look to apply it live.");
    // Search/category still govern the thumbs (and the count).
    if (relLookCategory !== "All" || relLookSearch.trim())
      applyLookFilter();
  } finally { setRelJobBusy(false); }
}
$("rel-previews-btn").addEventListener("click", loadPresetPreviews);

// ---- Multi-light animation + solo (bundle 16) -------------------
// Every rig light (key/fill/rim/back + user lights) keyframes on
// its own: the end/mid sliders edit the light chosen in
// #rel-anim-light, each light remembers its own end/mid values
// and on/off, and sliderSettings emits all of them into
// animation.end/mid (the engine interpolates per light).
// Solo is preview-only: liveRelight sends solo_light and the
// engine isolates that light for the preview frame; renders and
// saved presets keep the full rig.
function relAnimBase(name) {
  const light = ensureRelightLights()
    .find((l) => l.name === name);
  if (name === "key")
    return { azimuth: Number($("rel-az").value),
             elevation: Number($("rel-el").value),
             intensity: Number($("rel-int").value),
             color: $("rel-color").value };
  return light ? { azimuth: light.azimuth,
                   elevation: light.elevation,
                   intensity: light.intensity,
                   color: light.color }
    : { azimuth: 0, elevation: 45, intensity: 1,
        color: "#ffffff" };
}
function relAnimEntry(name) {
  if (!relAnimLights[name]) {
    const base = relAnimBase(name);
    // Key keeps the legacy slider defaults; other lights start
    // from a visible move (+90° azimuth) so ticking Animate
    // does something you can see, then you tune it.
    relAnimLights[name] = name === "key" ? {
      on: false, midOn: false,
      end: { azimuth: Number($("rel-end-az").value),
             elevation: Number($("rel-end-el").value),
             intensity: Number($("rel-end-int").value),
             color: $("rel-end-color").value },
      mid: { azimuth: Number($("rel-mid-az").value),
             elevation: Number($("rel-mid-el").value),
             intensity: Number($("rel-mid-int").value),
             color: $("rel-mid-color").value },
    } : {
      on: false, midOn: false,
      end: { ...base,
             azimuth: (base.azimuth + 90) % 360 },
      mid: { ...base,
             azimuth: (base.azimuth + 45) % 360,
             intensity: Math.min(3, base.intensity * 1.25) },
    };
  }
  return relAnimLights[name];
}
function relAnimCaptureSliders() {
  // Sliders currently show relAnimSelected's values; store them
  // before switching lights or reading the whole animation.
  const entry = relAnimEntry(relAnimSelected);
  entry.end = { azimuth: Number($("rel-end-az").value),
    elevation: Number($("rel-end-el").value),
    intensity: Number($("rel-end-int").value),
    color: $("rel-end-color").value };
  entry.mid = { azimuth: Number($("rel-mid-az").value),
    elevation: Number($("rel-mid-el").value),
    intensity: Number($("rel-mid-int").value),
    color: $("rel-mid-color").value };
  entry.midOn = $("rel-mid").checked;
  const on = $("rel-anim-light-on");
  if (on) entry.on = on.checked;
  return entry;
}
function relAnimSummaryText() {
  const names = Object.keys(relAnimLights)
    .filter((n) => relAnimLights[n].on);
  if (!$("rel-anim").checked)
    return names.length
      ? `animation off (${names.join(", ")} keyframed, ` +
        "tick Animate lights to play them)"
      : "no lights keyframed yet";
  return names.length
    ? "animating: " + names.map((n) => n +
        (relAnimLights[n].midOn ? " (mid)" : "")).join(", ")
    : "animation on but no light ticked — tick Animate " +
      "this light";
}
function syncRelAnimControls() {
  const select = $("rel-anim-light");
  if (!select) return;
  const names = ensureRelightLights().map((l) => l.name);
  if (!names.includes(relAnimSelected))
    relAnimSelected = names[0] || "key";
  const current = [...select.options].map((o) => o.value);
  if (current.join(",") !== names.join(",")) {
    select.innerHTML = names.map((n) =>
      `<option value="${esc(n)}">${esc(n)}` +
      `${relAnimLights[n] && relAnimLights[n].on
        ? " ●" : ""}</option>`).join("");
  }
  select.value = relAnimSelected;
  const entry = relAnimEntry(relAnimSelected);
  $("rel-anim-light-on").checked = entry.on;
  $("rel-mid").checked = entry.midOn;
  const set = (id, v) => { $(id).value = v; syncSliderValue(id); };
  set("rel-end-az", entry.end.azimuth);
  set("rel-end-el", entry.end.elevation);
  set("rel-end-int", entry.end.intensity);
  $("rel-end-color").value = entry.end.color;
  set("rel-mid-az", entry.mid.azimuth);
  set("rel-mid-el", entry.mid.elevation);
  set("rel-mid-int", entry.mid.intensity);
  $("rel-mid-color").value = entry.mid.color;
  $("rel-anim-summary").textContent = relAnimSummaryText();
  if (typeof drawRelightCurve === "function")
    drawRelightCurve();
}
function relightAnimationSettings() {
  if (!$("rel-anim").checked) return null;
  relAnimCaptureSliders();
  const end = {}, mid = {};
  let anyMid = false;
  for (const [name, entry] of Object.entries(relAnimLights)) {
    if (!entry.on) continue;
    end[name] = { ...entry.end };
    if (entry.midOn) { mid[name] = { ...entry.mid }; anyMid = true; }
  }
  if (!Object.keys(end).length) return null;
  const animation = { easing: $("rel-easing").value,
    loop: $("rel-anim-loop").value, end };
  if (anyMid) {
    animation.mid_at = Number($("rel-mid-at").value);
    animation.mid = mid;
  }
  return animation;
}
function seedRelAnimFromSettings(anim) {
  // A preset's animation replaces the per-light keyframes
  // wholesale (a preset without animation turns it all off, so
  // Render never silently keeps the previous look's move).
  relAnimLights = {};
  const end = (anim && anim.end) || {};
  const mid = (anim && anim.mid) || {};
  for (const name of new Set([...Object.keys(end),
                              ...Object.keys(mid)])) {
    if (["exposure", "ambient_intensity"].includes(name))
      continue;
    const entry = relAnimEntry(name);
    entry.on = !!end[name];
    entry.midOn = !!mid[name];
    if (end[name]) entry.end = { ...entry.end, ...end[name] };
    if (mid[name]) entry.mid = { ...entry.mid, ...mid[name] };
  }
  $("rel-anim").checked = Object.values(relAnimLights)
    .some((e) => e.on);
  if (anim && anim.easing) $("rel-easing").value = anim.easing;
  if (anim && anim.loop) $("rel-anim-loop").value = anim.loop;
  if (anim && anim.mid_at !== undefined)
    $("rel-mid-at").value = anim.mid_at;
  syncRelAnimControls();
}
function setRelightSolo(name) {
  relightSoloLight = name && name !== relightSoloLight
    ? name : "";
  const status = $("rel-solo-status");
  const clear = $("rel-solo-clear");
  if (clear) clear.hidden = !relightSoloLight;
  if (status) status.textContent = relightSoloLight
    ? `Solo preview: only the ${relightSoloLight} light is ` +
      "contributing (ambient off too). Render and saved " +
      "presets keep the full rig — Clear solo to see it again."
    : "Solo (in the light list) previews one light's " +
      "contribution alone — the render keeps the full rig. " +
      "End/mid values below belong to the light chosen here; " +
      "start values are that light's current settings.";
  renderLightList();
  queueLiveRelight();
}
function initRelAnimControls() {
  const select = $("rel-anim-light");
  if (!select || select.dataset.wired) return;
  select.dataset.wired = "1";
  select.addEventListener("change", () => {
    relAnimCaptureSliders();
    relAnimSelected = select.value;
    syncRelAnimControls();
  });
  $("rel-anim-light-on").addEventListener("change", (e) => {
    relAnimEntry(relAnimSelected).on = e.target.checked;
    if (e.target.checked) $("rel-anim").checked = true;
    syncRelAnimControls();
    queueLiveRelight();
  });
  $("rel-anim").addEventListener("change", (e) => {
    // Ticking the master with nothing keyframed animates the
    // selected light (legacy behaviour: tick = key moves).
    if (e.target.checked &&
        !Object.values(relAnimLights).some((x) => x.on))
      relAnimEntry(relAnimSelected).on = true;
    syncRelAnimControls();
  });
  $("rel-mid").addEventListener("change", (e) => {
    relAnimEntry(relAnimSelected).midOn = e.target.checked;
    if (e.target.checked) {
      relAnimEntry(relAnimSelected).on = true;
      $("rel-anim").checked = true;
    }
    syncRelAnimControls();
  });
  for (const id of ["rel-end-az", "rel-end-el", "rel-end-int",
                    "rel-end-color", "rel-mid-az", "rel-mid-el",
                    "rel-mid-int", "rel-mid-color"])
    $(id).addEventListener("input", () => {
      relAnimCaptureSliders();
      $("rel-anim-summary").textContent =
        relAnimSummaryText();
    });
  $("rel-solo-clear").addEventListener("click", () =>
    setRelightSolo(""));
  syncRelAnimControls();
}

function sliderSettings() {
  const az = Number($("rel-az").value), el = Number($("rel-el").value);
  const settings = {
    style: $("rel-style").value,
    cel_steps: Number($("rel-cel").value),
    specular_strength: Number($("rel-spec").value),
    shadow_strength: Number($("rel-shadow").value),
    glow_strength: Number($("rel-glow").value),
    gobo_pattern: $("rel-gobo").value,
    gobo_strength: Number($("rel-gobo-strength").value),
    gobo_angle: Number($("rel-gobo-angle").value),
    gobo_scale: Number($("rel-gobo-scale").value),
    gobo_softness: Number($("rel-gobo-softness").value),
    gobo_image: $("rel-gobo-image").value.trim(),
    god_rays_strength: Number($("rel-rays").value),
    god_rays_falloff: Number($("rel-rays-falloff").value),
    volumetric_cone_strength: Number($("rel-cone").value),
    shadow_tint: $("rel-shadow-tint").value,
    shadow_tint_strength: Number($("rel-shadow-tint-strength").value),
    alpha_bypass: $("rel-alpha-bypass").checked,
    key: { name: "key", azimuth: az, elevation: el,
           intensity: Number($("rel-int").value),
           color: $("rel-color").value },
  };
  const animation = relightAnimationSettings();
  if (animation) settings.animation = animation;
  extraRelightSettings(settings);
  // Studio rig: full lights[] (canonical + user-added) and the
  // overlay stack. Extra (non-light) tools stay dirty-only above,
  // so untouched defaults still never override a preset; the
  // named key/fill/rim/back dicts mirror lights[] for older
  // readers, and the backend merges them over the list.
  settings.lights = relightSettingsLights(settings);
  for (const light of settings.lights)
    if (["key", "fill", "rim", "back"].includes(light.name))
      settings[light.name] = { ...light };
  settings.overlays = relightOverlays.map((o) => ({ ...o }));
  return settings;
}
// Relight output module: same exclusive sequence/video rule and
// container->codec matrix as Generate (OM_CODECS above).

// AE Output Module Format Options (John 2026-12-20): one Format
// dropdown (PNG Sequence / Video / EXR); the panel below swaps
// with it. Every control is honoured by the backend
// (output_module.validate_options) — nothing decorative.
const FORMAT_OPTION_FIELDS = [
  ["channels", "Channels", "select", [["rgb","RGB"],["alpha","Alpha"],["rgb_alpha","RGB + Alpha"]]],
  ["depth", "Depth", "select", [[8,"8-bit"],["16","16-bit"]]],
  ["premultiplied", "Color", "select", [["true","Premultiplied (Matted)"],["false","Straight (Unmatted)"]]],
  ["resize_width", "Resize width (0 = source)", "number", 0, [0, 16384, 1]],
  ["resize_height", "Resize height (0 = source)", "number", 0, [0, 16384, 1]],
  ["resize_percent", "Resize % (0 = off)", "number", 0, [0, 400, "any"]],
  ["lock_aspect", "Lock aspect ratio", "check", true],
  ["resize_fit_only", "Fit inside resize box (never upscale)",
    "check", false],
  ["crop_top", "Crop top", "number", 0, [0, 16384, 1]],
  ["crop_bottom", "Crop bottom", "number", 0, [0, 16384, 1]],
  ["crop_left", "Crop left", "number", 0, [0, 16384, 1]],
  ["crop_right", "Crop right", "number", 0, [0, 16384, 1]],
  ["jpeg_quality", "JPEG quality", "number", 95, [1, 100, 1]],
  ["png_compression", "PNG compression 0-9", "number", 3, [0, 9, 1]],
  ["rate_control", "Bitrate encoding", "select", [["crf","CRF quality"],["vbr","VBR, 1 pass"],["cbr","CBR"]]],
  ["bitrate_mbps", "Target bitrate (Mbps)", "number", 15, [0.1, 1000, "any"]],
  ["max_bitrate_mbps", "Max bitrate Mbps (VBR, 0 = none)", "number", 0, [0, 1000, "any"]],
  ["keyframe_distance", "Key frame distance (0 = auto)", "number", 0, [0, 100000, 1]],
  ["codec_profile", "Codec profile (blank = auto)", "text", ""],
  ["codec_level", "Codec level (blank = auto)", "text", ""],
  ["hardware_encoding", "Performance / encoding", "select",
    [["software","Software Encoding"],["auto","Hardware Encoding (auto)"],
     ["nvenc","NVIDIA NVENC"],["qsv","Intel Quick Sync"],
     ["videotoolbox","Apple VideoToolbox"],["vaapi","VAAPI"],["amf","AMD AMF"]]],
  ["prores_profile", "ProRes profile 0-5", "number", 3, [0, 5, 1]],
  ["starting_frame", "Starting frame #", "number", 0, [0, 1000000, 1]],
  ["skip_existing", "Skip existing frames", "check", false],
  ["exr_depth", "EXR depth", "select", [["half","16-bit half float"],["float","32-bit float"]]],
  ["exr_compression", "EXR compression", "select",
    [["zip","ZIP"],["none","None"],["rle","RLE"],["piz","PIZ"]]],
];
// Which fields the selected format actually honours (mirrors
// output_module.validate_options + the writers): sending a stale
// invalid video field with a sequence render used to fail the
// whole job over a control that could not affect it.
const FORMAT_OPTION_RELEVANCE = {
  sequence: ["channels", "depth", "premultiplied", "resize_width",
    "resize_height", "resize_percent", "lock_aspect",
    "resize_fit_only", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "jpeg_quality",
    "png_compression", "starting_frame", "skip_existing"],
  video: ["channels", "premultiplied", "resize_width",
    "resize_height", "resize_percent", "lock_aspect",
    "resize_fit_only", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "rate_control",
    "bitrate_mbps", "max_bitrate_mbps", "keyframe_distance",
    "codec_profile", "codec_level", "hardware_encoding",
    "prores_profile"],
  exr: ["channels", "premultiplied", "resize_width",
    "resize_height", "resize_percent", "lock_aspect",
    "resize_fit_only", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "starting_frame",
    "skip_existing", "exr_depth", "exr_compression"],
};
// Collapsible sections inside Format Options (v0.261.0): the
// 26 fields used to render as one always-expanded wall, most of
// them irrelevant to the chosen format. Groups are built once
// (ids/listeners/persistence unchanged); syncFormatOptions hides
// fields the current mode (+ EXR companion) does not honour --
// the same FORMAT_OPTION_RELEVANCE set the payload uses, so what
// you see is exactly what can affect the render.
const FORMAT_OPTION_GROUPS = [
  ["Image", ["channels", "depth", "premultiplied",
    "jpeg_quality", "png_compression"]],
  ["Resize & Crop", ["resize_width", "resize_height",
    "resize_percent", "lock_aspect", "resize_fit_only",
    "crop_top", "crop_bottom",
    "crop_left", "crop_right"]],
  ["Video Encode", ["rate_control", "bitrate_mbps",
    "max_bitrate_mbps", "keyframe_distance", "codec_profile",
    "codec_level", "hardware_encoding", "prores_profile"]],
  ["EXR", ["exr_depth", "exr_compression"]],
  ["Sequence", ["starting_frame", "skip_existing"]],
];
function formatOptionRelevant(prefix) {
  const modeEl = $(prefix + "-output-mode");
  const mode = modeEl ? modeEl.value : "sequence";
  const companion = prefix === "gen"
    ? ($("gen-exr-companion") && $("gen-exr-companion").checked)
    : ($("rel-also-exr") && $("rel-also-exr").checked);
  const relevant = new Set(FORMAT_OPTION_RELEVANCE[mode] ||
    FORMAT_OPTION_RELEVANCE.sequence);
  if (companion && mode !== "exr") {
    relevant.add("exr_depth"); relevant.add("exr_compression");
    relevant.add("starting_frame"); relevant.add("skip_existing");
  }
  return relevant;
}
function formatFieldDirty(prefix, key) {
  const field = FORMAT_OPTION_FIELDS.find(([k]) => k === key);
  const el = $(`${prefix}-fo-${key}`);
  if (!field || !el) return false;
  const [, , kind, def] = field;
  if (kind === "check") return el.checked !== def;
  if (key === "premultiplied") return el.value !== "true";
  if (kind === "select") return el.value !== String(def[0][0]);
  if (kind === "text") return el.value.trim() !== def;
  const raw = el.value.trim();
  return raw !== "" && Number(raw) !== def;
}
function syncFormatOptions(prefix) {
  let relevant;
  try { relevant = formatOptionRelevant(prefix); }
  catch (e) {
    // renderOutputModule runs once before the const tables above
    // initialise; the post-build call syncs for real.
    if (e instanceof ReferenceError) return;
    throw e;
  }
  const host = $(prefix + "-format-options");
  if (!host) return;
  let firstVisible = null, anyOpen = false;
  host.querySelectorAll(".fo-group").forEach((group) => {
    let visible = 0, dirty = 0;
    group.querySelectorAll("[data-fo-key]").forEach((label) => {
      const key = label.dataset.foKey;
      label.hidden = !relevant.has(key);
      if (!label.hidden) {
        visible++;
        if (formatFieldDirty(prefix, key)) dirty++;
      }
    });
    group.hidden = !visible;
    if (visible && !firstVisible) firstVisible = group;
    if (visible && group.open) anyOpen = true;
    const badge = group.querySelector(".fo-badge");
    if (badge) {
      badge.hidden = !dirty;
      badge.textContent = dirty ? String(dirty) : "";
      badge.title = dirty
        ? `${dirty} changed field(s) in this section` : "";
    }
  });
  // Never leave every visible section shut (e.g. switching to
  // Video with only the now-hidden Sequence section open).
  if (firstVisible && !anyOpen) firstVisible.open = true;
}
function buildFormatOptions(prefix) {
  const host = $(prefix + "-format-options");
  if (!host || host.children.length) return;
  const byKey = Object.fromEntries(
    FORMAT_OPTION_FIELDS.map((f) => [f[0], f]));
  const grouped = new Set(
    FORMAT_OPTION_GROUPS.flatMap(([, keys]) => keys));
  const groups = FORMAT_OPTION_GROUPS.map(([name, keys], i) => {
    // A field missing from the group table still renders (in
    // the last section) rather than silently losing its control.
    const all = i === FORMAT_OPTION_GROUPS.length - 1
      ? [...keys, ...FORMAT_OPTION_FIELDS.map(([k]) => k)
          .filter((k) => !grouped.has(k))]
      : keys;
    const fields = all.map((key) => {
      const [, label, kind, def, range] = byKey[key];
      const id = `${prefix}-fo-${key}`;
      if (kind === "select")
        return `<label data-fo-key="${key}">${label} ` +
          `<select id="${id}">` +
          def.map(([v, t]) =>
            `<option value="${v}">${t}</option>`).join("") +
          "</select></label>";
      if (kind === "check")
        return `<label class="check" data-fo-key="${key}">` +
          `<input type="checkbox" id="${id}"` +
          (def ? " checked" : "") + `> ${label}</label>`;
      const bounds = range
        ? ` min="${range[0]}" max="${range[1]}" step="${range[2]}"` : "";
      return `<label data-fo-key="${key}">${label} ` +
        `<input type="${kind}" id="${id}"` +
        ` value="${def}"${bounds}></label>`;
    }).join("");
    return `<details class="fo-group" data-fo-group="${esc(name)}"` +
      (i === 0 ? " open" : "") + `><summary>${esc(name)} ` +
      '<span class="dirty-badge fo-badge" hidden></span>' +
      `</summary><div class="fo-group-body sliders">` +
      fields + "</div></details>";
  });
  host.innerHTML = groups.join("");
  // Persist on change (like the rest of the Output Module), so
  // closing the app keeps Format Options; an invalid field is
  // named and that change is not saved.
  host.querySelectorAll("input, select").forEach((el) => {
    el.addEventListener("change", () =>
      syncFormatOptions(prefix));
    el.addEventListener("change", () => saveFormatOptions(prefix));
  });
  syncFormatOptions(prefix);
}
function saveFormatOptions(prefix) {
  let patch;
  try {
    patch = prefix === "gen" ? generateSettingsPatch()
      : relightSettingsPatch();
  } catch (e) {
    $(prefix === "gen" ? "gen-settings-note" : "rel-status")
      .textContent = e.message + " That change was not saved.";
    return;
  }
  saveSettings(patch).catch((e) => {
    $(prefix === "gen" ? "gen-settings-note" : "rel-status")
      .textContent = "Could not save Format Options: " + e.message;
  });
  if (prefix === "gen" &&
      typeof scheduleGenerateReprobe === "function")
    scheduleGenerateReprobe();
}
function relightSettingsPatch() {
  return {
    relight_output_mode: $("rel-output-mode").value,
    relight_image_format: $("rel-imgfmt").value,
    relight_video_container: $("rel-container").value,
    relight_video_codec: $("rel-codec").value,
    relight_video_crf: Number($("rel-crf").value),
    output_options: { gen: collectOutputOptions("gen", true, true),
                      rel: collectOutputOptions("rel", true) },
    also_exr: $("rel-also-exr").checked };
}
function restoreFormatOptions(prefix, saved) {
  buildFormatOptions(prefix);
  if (!saved || typeof saved !== "object") return;
  for (const [key, , kind] of FORMAT_OPTION_FIELDS) {
    if (!(key in saved)) continue;
    const el = $(`${prefix}-fo-${key}`);
    if (!el) continue;
    if (kind === "check") el.checked = saved[key] === true;
    else if (key === "premultiplied")
      el.value = saved[key] === false ? "false" : "true";
    else el.value = saved[key];
    if (kind === "select" && !el.value && el.options.length)
      el.selectedIndex = 0;
  }
  syncFormatOptions(prefix);
}
// collectOutputOptions(prefix): fields relevant to the selected
// format, for the render payload. (prefix, true): every field,
// for persistence. (prefix, true, true): every field but invalid
// ones fall back to their default instead of throwing (the other
// side's half-typed field must not block this side's save).
// A cleared number field is its default, never Number("") === 0
// (clearing JPEG quality used to send 0 and fail the render).
function collectOutputOptions(prefix, all, lenient) {
  buildFormatOptions(prefix);
  const relevant = formatOptionRelevant(prefix);
  const out = {};
  for (const [key, label, kind, def, range] of FORMAT_OPTION_FIELDS) {
    if (!all && !relevant.has(key)) continue;
    const el = $(`${prefix}-fo-${key}`);
    if (!el) continue;
    const invalid = (want) => {
      if (lenient) { out[key] = def; return; }
      throw new Error(`Format Options: ${label} must be ${want} ` +
        `(default ${def === "" ? "blank" : def}) — fix it first.`);
    };
    if (kind === "check") { out[key] = el.checked; continue; }
    if (key === "premultiplied") {
      out[key] = el.value === "true"; continue;
    }
    if (kind === "select") {
      out[key] = key === "depth" ? Number(el.value) : el.value;
      continue;
    }
    if (kind === "text") {
      const v = el.value.trim();
      if (/[\s;|&$`]/.test(v)) { invalid("a simple token"); continue; }
      out[key] = v; continue;
    }
    const raw = el.value.trim();
    if (raw === "") { out[key] = def; continue; }
    const num = Number(raw);
    const whole = range && range[2] === 1;
    if (!Number.isFinite(num) || (whole && !Number.isInteger(num)) ||
        (range && (num < range[0] || num > range[1]))) {
      invalid(range
        ? `${whole ? "a whole number" : "a number"} ` +
          `${range[0]}-${range[1]}`
        : "a number");
      continue;
    }
    out[key] = num;
  }
  return out;
}
buildFormatOptions("gen"); buildFormatOptions("rel");
$("gen-input").addEventListener("input", enforceFormatForInput);
$("gen-input").addEventListener("change", enforceFormatForInput);
$("gen-output-mode").addEventListener("change", enforceFormatForInput);
enforceFormatForInput();
// Still/image-model input cannot encode a movie (John's rule):
// Video is disabled and a Video selection flips to an image
// sequence. EXR stays available -- the backend resolves a still
// to sequence OR multi-layer EXR (output_module.resolve), so the
// hint must not claim PNG is forced when EXR is selected.
function enforceFormatForInput() {
  const input = ($("gen-input") ? $("gen-input").value : "").trim();
  const isVideo = /\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(input);
  const mode = $("gen-output-mode");
  if (!mode) return;
  const videoOpt = [...mode.options].find((o) => o.value === "video");
  if (videoOpt) videoOpt.disabled = !!input && !isVideo;
  let flipped = false;
  if (input && !isVideo && mode.value === "video") {
    mode.value = "sequence"; flipped = true;
  }
  $("gen-format-force").textContent = !(input && !isVideo) ? ""
    : mode.value === "exr"
      ? "Still image / image-model input: Video is unavailable; " +
        "OpenEXR Sequence selected (frame-by-frame, all passes " +
        "in one file)."
      : "Still image / image-model input: " +
        (flipped ? "Format forced to Image Sequence"
                 : "Image Sequence selected") +
        " (frame-by-frame; there is no movie to encode). " +
        "OpenEXR Sequence is also available.";
  if (typeof renderOutputModule === "function") renderOutputModule();
}
function renderRelightOutputModule() {
  const mode = $("rel-output-mode").value;
  document.querySelectorAll("[data-rom]").forEach((el) => {
    el.hidden = el.dataset.rom !== mode;
  });
  const container = $("rel-container").value;
  [...$("rel-codec").options].forEach((o) => {
    o.disabled = !OM_CODECS[container].includes(o.value);
  });
  if (!OM_CODECS[container].includes($("rel-codec").value))
    $("rel-codec").value = OM_CODECS[container][0];
  const codec = $("rel-codec").value;
  $("rel-crf").disabled = codec === "prores";
  const ext = { png: "png", jpeg: "jpg", tiff: "tif" }[$("rel-imgfmt").value];
  let files = mode === "sequence" ? `relit/frame_0000.${ext} …`
    : `relit.${container} (no sequence folder left behind)`;
  let warn = "";
  if (mode === "sequence" && $("rel-imgfmt").value === "jpeg")
    warn = " JPEG is lossy 8-bit — PNG/TIFF for compositing.";
  if (mode === "video" && codec === "prores")
    warn = " ProRes quality is fixed by profile; CRF does not apply.";
  $("rel-om-hint").textContent = `Will produce: ${files}.${warn}`;
  if (typeof syncFormatOptions === "function")
    syncFormatOptions("rel");
}
["rel-output-mode", "rel-imgfmt", "rel-container", "rel-codec",
 "rel-also-exr"].forEach(
  (id) => $(id).addEventListener("change", renderRelightOutputModule));
renderRelightOutputModule();
// Persist the Relight output module like Generate's, so closing the
// app keeps sequence/video + container/codec/CRF choices. An empty
// CRF is not saved (Number("") is 0 = silently lossless).
["rel-output-mode", "rel-imgfmt", "rel-container", "rel-codec",
 "rel-crf", "rel-also-exr"].forEach((id) =>
  $(id).addEventListener("change", () => {
    const crf = $("rel-crf").value;
    if (!isWholeCrf(crf)) {
      $("rel-status").textContent =
        "Quality (CRF) must be a whole number 0-51 — " +
        "that change was not saved.";
      return;
    }
    let patch;
    try { patch = relightSettingsPatch(); }
    catch (e) {
      $("rel-status").textContent = e.message +
        " That change was not saved.";
      return;
    }
    saveSettings(patch).catch((e) => {
      $("rel-status").textContent =
        "Could not save Relight output settings: " + e.message;
    });
  }));
// Clicking a preset must move the sliders to that preset, or the
// next slider touch snaps back to the pre-preset look and the
// preset appears not to have applied.
function applyPresetToSliders(presetId) {
  const found = (state.presets || []).find((p) => p.id === presetId);
  // Custom presets ship their settings in status too
  // (custom_preset_settings); without them a custom click moved
  // no slider and the next touch snapped back to the old look.
  let st = found && found.settings;
  let label = found && found.label;
  if (!st) {
    const customs = state.custom_preset_settings || {};
    const name = Object.keys(customs).find(
      (n) => n.toLowerCase() === String(presetId).toLowerCase());
    if (name) { st = customs[name]; label = name; }
  }
  if (!st || typeof st !== "object") return false;
  return applySettingsToSliders(st, label, presetId);
}
function applySettingsToSliders(st, label, presetId) {
  if (!st || typeof st !== "object") return false;
  // Lights arrive as a list (built-ins / normalised customs) or
  // as named dicts (raw sliderSettings saves / imports).
  const lights = {};
  if (Array.isArray(st.lights))
    for (const l of st.lights) if (l && l.name) lights[l.name] = l;
  for (const name of ["key", "fill", "rim", "back"])
    if (st[name] && typeof st[name] === "object")
      lights[name] = { ...(lights[name] || {}), ...st[name] };
  const key = lights.key || {};
  // A preset / snapshot / history / project load is a complete
  // document, not a patch (animation and overlays below already
  // reset when absent): a control the incoming settings omit
  // returns to its startup default instead of leaking the
  // previous look's value into this one. Partial imports used to
  // keep e.g. the old gobo/cone/shadow-tint silently.
  const set = (id, v, dflt) => {
    if ($(id)) $(id).value = v !== undefined ? v : dflt; };
  set("rel-az", key.azimuth, 315); set("rel-el", key.elevation, 35);
  set("rel-int", key.intensity, 1.4);
  set("rel-color", key.color, "#ffd9a0");
  set("rel-cel", st.cel_steps, 3);
  set("rel-spec", st.specular_strength, 0.7);
  set("rel-shadow", st.shadow_strength, 0.55);
  set("rel-glow", st.glow_strength, 0.25);
  set("rel-style", st.style, "anime");
  set("rel-gobo", st.gobo_pattern, "none");
  set("rel-gobo-strength", st.gobo_strength, 0);
  set("rel-gobo-angle", st.gobo_angle, 0);
  set("rel-gobo-scale", st.gobo_scale, 1);
  set("rel-gobo-softness", st.gobo_softness, 0.35);
  set("rel-gobo-image", st.gobo_image || "", "");
  set("rel-rays", st.god_rays_strength, 0);
  set("rel-rays-falloff", st.god_rays_falloff, 1);
  set("rel-cone", st.volumetric_cone_strength, 0);
  set("rel-shadow-tint", st.shadow_tint, "#3355aa");
  set("rel-shadow-tint-strength", st.shadow_tint_strength, 0);
  $("rel-alpha-bypass").checked = st.alpha_bypass === true ||
    st.composite_alpha === false;
  // Animation controls: a preset without animation turns it off,
  // so Render does not silently keep the previous look's move.
  const anim = (st.animation && typeof st.animation === "object")
    ? st.animation : {};
  seedRelAnimFromSettings(anim);
  // Extra tools (fill/rim/back/ambient/fog/rim strength/post...):
  // set every control the preset specifies and mark it dirty, so
  // a following manual Render/Save sends the preset's values --
  // untouched defaults must never override the preset, and the
  // back light only enables when the preset enables it.
  if (typeof buildRelightExtraTools === "function")
    buildRelightExtraTools();
  relightFillEnabled = !lights.fill || lights.fill.enabled !== false;
  relightRimEnabled = !lights.rim || lights.rim.enabled !== false;
  relightBackEnabled = !!(lights.back && lights.back.enabled === true);
  // Extra tools are dirty-only in sliderSettings(), so a tool the
  // incoming look omits must be reset AND un-dirtied: preset A
  // setting fog/grain then preset B (no fog/grain) used to render
  // B with A's fog/grain still dirty and sent to the engine.
  relightExtraDirty.clear();
  for (const t of RELIGHT_EXTRA_TOOLS) {
    const el0 = $("rel-x-" + t.key);
    if (el0) { el0.value = t.def; syncExtraToolValue(t.key); }
  }
  for (const t of RELIGHT_EXTRA_TOOLS) {
    let v;
    const nested = /^(fill|rim|back)_(intensity|color)$/.exec(t.key);
    if (nested) v = (lights[nested[1]] || {})[nested[2]];
    else if (t.key.startsWith("key_"))
      v = key[t.key.slice(4)];
    else v = st[t.key];
    if (v === undefined) continue;
    const el = $("rel-x-" + t.key);
    if (!el) continue;
    el.value = v;
    relightExtraDirty.add(t.key);
    syncExtraToolValue(t.key);
  }
  if (typeof syncLightHandle === "function") syncLightHandle();
  // Every readout follows the sliders the preset just moved.
  RELIGHT_SLIDERS.forEach((id) => syncSliderValue(id));
  relightActivePresetId = String(presetId);
  seedRelightLightsFromSettings(st, lights);
  relightOverlays = Array.isArray(st.overlays)
    ? st.overlays.map((o) => ({ ...o })) : [];
  relightSelectedOverlay =
    (relightOverlays[0] && relightOverlays[0].id) || "";
  renderLightList(); renderOverlayList(); syncLightHandle();
  document.querySelectorAll("#rel-previews button").forEach((b) =>
    b.classList.toggle("active-preset",
      b.dataset.presetId === relightActivePresetId));
  refreshDirtyBadges();
  // A preset / timeline / project load is an edit like any
  // other: undoable, and named in the history panel.
  if (typeof relNoteEdit === "function") relNoteEdit(true);
  return true;
}
async function renderRelight(preset) {
  if (preset) applyPresetToSliders(preset);
  if (relJobBusy) { relJobBusyNote(); return; }
  const job = $("rel-job").value.trim();
  if (!job) {
    $("rel-status").textContent =
      "Error: pick a generated AMVFX job folder first — relighting " +
      "needs its passes.";
    return;
  }
  // Empty CRF: Number("") === 0 would silently render lossless
  // (Generate already refuses this; Relight did not).
  const crfRaw = $("rel-crf").value;
  if (!isWholeCrf(crfRaw)) {
    $("rel-status").textContent =
      "Error: Quality (CRF) must be a whole number 0-51 " +
      "(0 = lossless, 18 is " +
      "the default) — fix it before rendering.";
    return;
  }
  // A filled custom-name field saves (and, on a name clash,
  // overwrites) that preset on every Render, not just Save preset.
  const saveName = preset ? "" : $("rel-custom-name").value.trim();
  const existingPreset = existingCustomName(state.custom_presets,
    saveName);
  if (existingPreset &&
      !confirmReplaceCustom("preset", existingPreset)) {
    $("rel-status").textContent =
      `Render cancelled — existing preset “${existingPreset}” ` +
      "kept. Clear the custom name to render without saving.";
    return;
  }
  try { collectOutputOptions("rel"); }
  catch (e) {
    $("rel-status").textContent = "Error: " + e.message;
    return;
  }
  setRelJobBusy(true);
  try {
  $("rel-status").textContent = "Relighting with all passes…";
  const body = { job_dir: job,
    output_mode: $("rel-output-mode").value,
    image_format: $("rel-imgfmt").value,
    video_container: $("rel-container").value,
    video_codec: $("rel-codec").value,
    video_crf: Number($("rel-crf").value),
    output_options: collectOutputOptions("rel"),
    also_exr: $("rel-also-exr").checked,
    frame_range: workAreaPayload(job) };
  if (preset) body.preset = preset; else body.settings = sliderSettings();
  const name = $("rel-custom-name").value.trim();
  if (!preset && name) body.save_custom_preset = name;
  const r = await runJob("relight", body, "rel-progress")
    .catch((e) => ({ error: e.message }));
  if (body.save_custom_preset && !r.error)
    // Fire-and-forget used to be an unhandled rejection when the
    // engine hiccuped; the render result below is the truth that
    // matters, and the preset list refreshes on the next status.
    refreshStatus().catch(() => {});
  if ($("rel-job").value.trim() !== job) {
    // The render is real and on disk in the old job folder, but
    // painting its status/result over the job now on screen would
    // attribute it to the wrong clip.
    $("rel-status").textContent = r.error
      ? `Relight of ${job} failed: ${r.error} (the job changed ` +
        "while rendering)"
      : `Relit ${r.frames} frame(s) in ${job} — but the job changed ` +
        "while rendering, so its result was not shown.";
    return;
  }
  if (r.error) { $("rel-status").textContent = "Error: " + r.error; return; }
  $("rel-status").textContent =
    (preset ? `Preset “${preset}” — ` : "") +
    `Relit ${r.frames} frame(s)` +
    (r.frame_range ? ` (work area frames ` +
      `${r.frame_range.start + 1}-${r.frame_range.end + 1})`
      : "") +
    ` using passes: ${(r.used_passes || []).join(", ")}` +
    ((r.derived || []).length ? ` · derived: ${r.derived.join(", ")}` : "") +
    (r.output_mode === "video" ? ` · video: ${r.relit_video} @ ${r.fps} fps`
                               : ` · sequence: ${r.relit_dir}`) +
    ((r.warnings || []).length
      ? ` · ⚠ ${r.warnings.join("; ")}` : "") +
    (r.audio && r.output_mode !== "video"
      ? ` · audio: ${r.audio.note}` : "") +
    (r.saved_custom_preset
      ? (r.replaced_custom_preset
          ? ` · replaced custom preset “${r.replaced_custom_preset}”`
          : ` · saved custom preset “${r.saved_custom_preset}”`)
      : "");
  if (r.first_frame) {
    const img = $("rel-result");
    // Every preset render overwrites the SAME first-frame path, so
    // re-assigning the identical URL showed the previous preset
    // (Sunset stuck through Golden Hour/Horror Red). Cache-bust
    // like live relight/stage already do.
    const url = (await fileUrl(r.first_frame)) + "&t=" + Date.now();
    if ($("rel-job").value.trim() === job) {
      img.src = url; img.hidden = false;
    }
  }
  } finally { setRelJobBusy(false); }
}
$("rel-render").addEventListener("click", () => renderRelight(null));
$("rel-alpha-bypass").addEventListener("change", () => liveRelight());
$("rel-plate-btn").addEventListener("click", async () => {
  const job = $("rel-job").value.trim();
  if (!job) { $("rel-status").textContent =
    "Error: pick a generated job folder first — the plate is " +
    "built from its passes."; return; }
  const btn = $("rel-plate-btn");
  if (btn.disabled) return;
  btn.disabled = true;
  $("rel-status").textContent =
    `Exporting character plate from ${job}…`;
  try {
    const r = await api("POST", "/api/character-plate",
      { job_dir: job,
        premultiplied: $("rel-plate-premult").checked })
      .catch((e) => ({ error: e.message }));
    $("rel-status").textContent = r.error ? "Error: " + r.error
      : `Character plate: ${r.frames} frame(s) in ${r.out_dir} ` +
        `(passes: ${r.passes.join(", ")}) — load it in Stage & Looks.`;
  } finally { btn.disabled = false; }
});
$("rel-clean-plate-btn").addEventListener("click", async () => {
  const job = $("rel-job").value.trim();
  if (!job) { $("rel-status").textContent =
    "Error: pick a generated job folder first — the clean plate " +
    "is built from its source + alpha (+ depth) passes."; return; }
  const btn = $("rel-clean-plate-btn");
  if (btn.disabled) return;
  btn.disabled = true;
  $("rel-status").textContent =
    `Solving clean plate from ${job}…`;
  try {
    const r = await api("POST", "/api/clean-plate", {
      job_dir: job,
      mode: $("rel-clean-mode").value,
      hero_frame: Number($("rel-clean-hero").value) || 0,
      dilate_px: Number($("rel-clean-dilate").value) || 0,
      bg_light_amount: Number($("rel-clean-bglight").value) || 0,
      // Background light follows the rig key direction.
      bg_azimuth: Number($("rel-az").value),
      bg_elevation: Number($("rel-el").value),
    }).catch((e) => ({ error: e.message }));
    if (r.error) {
      $("rel-status").textContent = "Error: " + r.error;
      return;
    }
    $("rel-status").textContent =
      `Clean plate: ${r.frames} frame(s) in ${r.out_dir} ` +
      `(${r.mode} mode, hole ${(r.hole_fraction * 100).toFixed(0)}%` +
      `${r.bg_depth ? ", background depth exported" : ""}` +
      `${r.bg_light ? ", background-lit plate exported" : ""}) — ` +
      `use it in Stage → Use clean plate.` +
      ((r.warnings || []).length
        ? ` ⚠ ${r.warnings.join("; ")}` : "");
    if (r.before_frame && r.first_frame) {
      const before = $("rel-clean-before"), after = $("rel-clean-after");
      before.src = (await fileUrl(r.before_frame)) + "&t=" + Date.now();
      after.src = (await fileUrl(r.first_frame)) + "&t=" + Date.now();
      before.hidden = false; after.hidden = false;
    }
  } finally { btn.disabled = false; }
});

async function exportDepthMesh(statusId) {
  const job = $("rel-job").value.trim();
  const status = $(statusId);
  if (!job) {
    status.textContent =
      "Error: pick a generated job folder first — the mesh is " +
      "built from its source + alpha + depth passes.";
    return;
  }
  status.textContent =
    "Building background mesh + character extrude (WIP)…";
  const r = await api("POST", "/api/depth-mesh", {
    job_dir: job,
    step: Number($("rel-mesh-step").value) || 4,
    fov_deg: Number($("rel-mesh-fov").value) || 50,
    character_mode: $("rel-mesh-char").value,
    lights: [
      { name: "key", azimuth: Number($("rel-az").value),
        elevation: Number($("rel-el").value),
        color: $("rel-color").value,
        intensity: Number($("rel-int").value) },
      { name: "fill", azimuth: (Number($("rel-az").value) + 90) % 360,
        elevation: 15, color: "#bcd2ff", intensity: 0.5 },
      { name: "rim", azimuth: (Number($("rel-az").value) + 180) % 360,
        elevation: 40, color: "#ffffff", intensity: 1.0 },
    ],
  }).catch((e) => ({ error: e.message }));
  status.textContent = r.error ? "Error: " + r.error
    : `Depth mesh (WIP - experimental, may not work yet): ` +
      `background ${r.background_mesh.vertices} verts / ` +
      `${r.background_mesh.faces} faces, character ` +
      `${r.character_mesh.vertices} verts in ${r.out_dir} — ` +
      `run build_blender_scene.py in Blender for Cycles, or ` +
      `AE panel Z-Stack v2 for layered 3D. ` +
      ((r.warnings || []).join(" "));
}
$("rel-depth-mesh-btn").addEventListener("click",
  () => exportDepthMesh("rel-status"));
// Save preset used to run a full relight render: it demanded a job
// folder and a valid CRF, overwrote the job's relit output, and if
// the render failed the preset was never saved.  Save the slider
// settings directly -- no job, no render, nothing overwritten.
$("rel-save-custom").addEventListener("click", async () => {
  if (relJobBusy) { relJobBusyNote(); return; }
  const name = $("rel-custom-name").value.trim();
  if (!name) {
    $("rel-status").textContent = "Name your custom preset first.";
    return;
  }
  const existing = existingCustomName(state.custom_presets, name);
  if (existing && !confirmReplaceCustom("preset", existing)) {
    $("rel-status").textContent =
      `Save cancelled — existing preset “${existing}” kept.`;
    return;
  }
  setRelJobBusy(true);
  try {
    const r = await api("POST", "/api/custom-preset",
      { name, settings: sliderSettings() })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error || !Array.isArray(r.custom_presets)) {
      $("rel-status").textContent = "Save failed: " +
        ((r && r.error) || "engine returned no preset list");
      showToast($("rel-status").textContent, "error");
      return;
    }
    state.custom_presets = r.custom_presets;
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
      renderLookCards(true);
    $("rel-status").textContent =
      (r.replaced
        ? `Replaced custom preset “${r.replaced}”`
        : `Saved custom preset “${r.saved || name}”`) +
      " — kept across updates, apply it from the Presets list." +
      ((r.adjustments || []).length
        ? ` · ⚠ settings adjusted: ${r.adjustments.join("; ")}` : "");
    showToast((r.replaced ? "Replaced" : "Saved") +
      ` custom preset “${r.saved || r.replaced || name}”`,
      (r.adjustments || []).length ? "warning" : "success", {
        actionLabel: "Open Presets",
        onAction: () => goto("presets") });
  } finally { setRelJobBusy(false); }
});

// ---- updates ----
// Overlapping checks (startup + manual click) raced with no
// sequence guard, so a slower older reply could repaint stale
// notes over the newer result; Apply had no busy guard at all, so
// a double-click (or the auto-update countdown firing after a
// manual Apply) started a second update job whose "already
// running" error overwrote the restart countdown.
let updateCheckSeq = 0;
let updateApplying = false;
// ---- Updates tab visuals (bundle 11) ----
// Version journey (current -> latest), changelog cards and
// labelled extension-sync rows. Pure builders, node-tested; every
// value comes from /api/update/check, /api/changelog or the
// read-only host sync status — nothing invented client-side.
let lastUpdateInfo = null;
function versionJourney(info, currentVersion) {
  const current = (info && info.current) || currentVersion || "…";
  if (!info)
    return { state: "unchecked", nodes: [
      { label: "You are on", version: "v" + current,
        note: "installed" },
      { label: "Latest", version: "not checked yet",
        note: "Check now asks GitHub" }] };
  if (info.error)
    return { state: "error", nodes: [
      { label: "You are on", version: "v" + current,
        note: "installed" },
      { label: "Latest", version: "check failed",
        note: String(info.error) }] };
  if (!info.update_available)
    return { state: "current", nodes: [
      { label: "You are on", version: "v" + current,
        note: "installed" },
      { label: "Latest", version: "v" + (info.latest || current),
        note: "up to date — nothing to install" }] };
  const modelChanges = (info.model_changes || []).length;
  const commits = (info.recent_commits || []).length;
  return { state: "available", nodes: [
    { label: "You are on", version: "v" + current,
      note: "installed" },
    { label: "Update to", version: "v" + info.latest,
      note: [commits ? `${commits} recent commit(s)` : "",
        modelChanges
          ? `${modelChanges} model change(s) — named below`
          : "no model changes",
        "settings, presets, models and venv preserved"]
        .filter(Boolean).join(" · ") }] };
}
function renderUpdateJourney() {
  const host = $("update-journey");
  if (!host) return;
  const journey = versionJourney(lastUpdateInfo, state.version);
  host.innerHTML = journey.nodes.map((node, i) =>
    (i ? `<span class="journey-arrow" aria-hidden="true">→</span>`
      : "") +
    `<div class="journey-node journey-${journey.state}">` +
    `<span class="journey-label">${esc(node.label)}</span>` +
    `<b class="journey-version">${esc(node.version)}</b>` +
    `<span class="journey-note">${esc(node.note)}</span></div>`
  ).join("");
}
function updateNotesRows(info) {
  info = info || {};
  const rows = [];
  for (const c of info.model_changes || [])
    rows.push({ badge: "Model " + (c.change || "change"),
      title: c.model || "", text: c.detail || "" });
  for (const c of info.recent_commits || [])
    rows.push({ badge: c.sha || "commit", title: "",
      text: c.message || "" });
  return rows;
}
function labelledRowsHtml(rows, emptyText) {
  if (!rows.length)
    return emptyText ? `<p class="hint">${esc(emptyText)}</p>` : "";
  return rows.map((r) =>
    `<div class="labelled-note"><span class="badge">` +
    `${esc(r.badge)}</span><span class="labelled-note-text">` +
    (r.title ? `<b>${esc(r.title)}</b> — ` : "") +
    `${esc(r.text)}</span></div>`).join("");
}
function renderUpdateSync() {
  const host = $("update-sync");
  if (!host) return;
  if (!state.version) {
    host.innerHTML = `<h3>Host extension sync</h3>` +
      `<p class="hint">Checking host copies…</p>`;
    return;
  }
  const rows = state.extension_sync || [];
  const summary = syncSummary(rows);
  host.innerHTML = `<h3>Host extension sync ` +
    `<span class="pill ${summary.state === "current" ? "on"
      : summary.state === "not-detected" ? "" : "warn"}">` +
    `${esc(summary.label)}</span></h3>` +
    (state.extension_sync_error
      ? `<p class="hint">${esc(state.extension_sync_error)}</p>`
      : syncRowsHtml(rows)) +
    `<p class="hint">After Effects, Blender and Resolve copies ` +
    `move with the app version; Fusion/Nuke layouts generate ` +
    `per job. Per-host sync lives on the Extensions tab.</p>`;
}
function changelogCards(archive, limit) {
  const entries = (archive || []).slice(0, limit || 6);
  return entries.map((e, i) => ({
    version: e.version || "", date: e.date || "",
    items: e.items || [], latest: i === 0,
    shownItems: (e.items || []).slice(0, i === 0 ? 6 : 1),
    more: Math.max(0, (e.items || []).length -
      (i === 0 ? 6 : 1)),
  }));
}
function renderUpdateChangelog(archive) {
  const host = $("update-changelog");
  if (!host) return;
  const cards = changelogCards(archive, 6);
  host.innerHTML = cards.length ? cards.map((c) =>
    `<div class="card changelog-card${c.latest
      ? " changelog-latest" : ""}">` +
    `<div class="ext-head"><h3>${esc(c.version)}</h3>` +
    (c.latest ? `<span class="pill on">latest</span>` : "") +
    `</div>` +
    (c.date ? labelledRow("Released", esc(c.date)) : "") +
    labelledRow("Changes",
      `${c.items.length} item(s)`) +
    `<ul class="changelog-items">` +
    c.shownItems.map((i) => `<li>${esc(i)}</li>`).join("") +
    `</ul>` +
    (c.more ? `<p class="hint">+ ${c.more} more in ` +
      `${c.latest ? "Latest Update" : "the archive"}.</p>` : "") +
    `</div>`).join("")
    : `<div class="card empty-state"><p>No changelog yet.</p></div>`;
}

async function checkUpdates() {
  const seq = ++updateCheckSeq;
  $("update-status").textContent = "Checking GitHub…";
  let info;
  try { info = await api("GET", "/api/update/check"); }
  catch (e) { info = { error: e.message }; }
  if (seq !== updateCheckSeq) return info; // a newer check owns the UI
  if (!info) info = { error: "no reply from the engine" };
  lastUpdateInfo = info;
  renderUpdateJourney();
  if (info.error) {
    $("update-status").textContent = "Update check failed: " + info.error;
    return info;
  }
  $("update-status").textContent = info.update_available
    ? `Update available: v${info.current} → v${info.latest}. ` +
      (info.apply_blocked
        ? `Note: ${info.apply_blocked}.`
        : `Settings, custom presets, models and venv are preserved.`)
    : `AMVFX v${info.current} is up to date.`;
  $("update-notes").innerHTML = labelledRowsHtml(
    updateNotesRows(info),
    info.update_available ? "" :
      "No model changes or new commits to report.");
  return info;
}
$("update-check").addEventListener("click", checkUpdates);
function renderFfmpegStatus(f) {
  const el = $("gen-ffmpeg-status");
  if (!el || !f) return;
  el.textContent = f.available
    ? `FFmpeg ready (${f.source}) — video output available.`
    : "FFmpeg not installed yet — image sequence / EXR work " +
      "without it; video output installs it automatically.";
}
$("gen-ffmpeg-install").addEventListener("click", async () => {
  const btn = $("gen-ffmpeg-install");
  if (btn.disabled) return;
  btn.disabled = true;
  $("gen-ffmpeg-status").textContent = "Installing FFmpeg…";
  try {
    // Polled job, not the synchronous route: the pip download can
    // run minutes (600s pip timeout) but the shell kills a silent
    // socket at 120s, which reported failure while the install
    // kept running. The job also gives a real progress bar.
    const r = await runJob("ffmpeg-install", {},
                           "gen-ffmpeg-progress");
    if (!r || r.error) throw new Error((r && r.error) ||
                                       "no reply from the engine");
    renderFfmpegStatus(r);
  } catch (e) {
    $("gen-ffmpeg-status").textContent =
      "FFmpeg install failed: " + e.message;
  } finally { btn.disabled = false; }
});
$("system-check").addEventListener("click", async () => {
  const out = $("system-check-out");
  out.textContent = "Checking GPU, memory, disk, FFmpeg, models…";
  try {
    const r = await api("GET", "/api/system-check");
    // Honour the engine's status: ok is true only with no
    // warn/error rows, and the headline says so -- a check full
    // of warnings must never read as a pass. Verdicts first
    // (lite/gpu x speed profile ready / needs X), then every row
    // with its status marker.
    const status = r.status ||
      (r.ok ? "ok" : "warn");
    const headline = status === "ok"
      ? "System Check: OK — everything ready."
      : status === "error"
        ? "System Check: ERRORS — see [error] rows below."
        : "System Check: WARNINGS — not everything is ready; " +
          "see [warn] rows below.";
    const verdicts = (r.verdicts || []).map((v) =>
      v.profile + "/" + v.speed_profile + ": " +
      (v.ready ? "ready"
               : "needs " + (v.needs || []).join("; ")));
    const rows = (r.rows || []).map((row) =>
      "[" + row.status + "] " + row.name + ": " + row.detail +
      (row.fix ? " -> " + row.fix : ""));
    out.textContent = [headline, ...verdicts, ...rows].join(" · ");
  } catch (e) {
    out.textContent = "System Check failed: " + e.message;
  }
});
$("diagnostics-export").addEventListener("click", async () => {
  const btn = $("diagnostics-export");
  const out = $("diagnostics-out");
  if (btn.disabled) return;
  btn.disabled = true;
  out.textContent = "Building diagnostics bundle (no footage)…";
  try {
    const r = await api("POST", "/api/diagnostics", {});
    if (!r || r.error || !r.amvfx_diagnostics)
      throw new Error((r && r.error) || "no reply from the engine");
    downloadJson(r, "amvfx-diagnostics-" +
      (r.version || "unknown") + ".json");
    out.textContent = "Diagnostics downloaded — no footage or " +
      "frames, paths as file names only. Review it before " +
      "sharing.";
  } catch (e) {
    out.textContent = "Diagnostics export failed: " + e.message;
  } finally { btn.disabled = false; }
});
$("workspace-cleanup").addEventListener("click", async () => {
  const btn = $("workspace-cleanup");
  const out = $("workspace-cleanup-out");
  if (btn.disabled) return;
  btn.disabled = true;
  try {
    // Dry run first, always: the confirm dialog names exactly
    // what would be deleted and how many bytes, and only an
    // explicit OK sends confirm:true. Active partial downloads,
    // finished models and job folders are never candidates.
    out.textContent = "Checking for stale partials and staging " +
      "orphans (dry run, nothing deleted)…";
    const plan = await api("POST", "/api/workspace-cleanup",
      { confirm: false, older_than_days: 7 });
    if (!plan || plan.error)
      throw new Error((plan && plan.error) ||
        "no reply from the engine");
    if (!plan.candidate_count) {
      out.textContent = "Workspace cleanup: " + plan.summary;
      return;
    }
    const listing = (plan.candidates || []).map((c) =>
      `${c.kind}: ${c.size_bytes} bytes — ${c.path}`).join("\n");
    if (!confirm(`Delete ${plan.candidate_count} item(s), ` +
        `${plan.candidate_bytes} bytes total?\n\n${listing}` +
        "\n\nActive partial downloads, finished models and " +
        "job folders are kept. This cannot be undone."))
    {
      out.textContent = "Workspace cleanup cancelled — " +
        plan.summary;
      return;
    }
    const r = await api("POST", "/api/workspace-cleanup",
      { confirm: true, older_than_days: 7 });
    if (!r || r.error)
      throw new Error((r && r.error) || "no reply from the engine");
    out.textContent = "Workspace cleanup: " + r.summary;
  } catch (e) {
    out.textContent = "Workspace cleanup failed: " + e.message;
  } finally { btn.disabled = false; }
});
$("sync-extensions").addEventListener("click", async () => {
  const btn = $("sync-extensions");
  if (btn.disabled) return;
  btn.disabled = true;
  $("update-status").textContent =
    "Syncing After Effects / Blender / Resolve copies…";
  try {
    const r = await api("POST", "/api/extensions/sync", {});
    if (!r || r.error)
      throw new Error((r && r.error) || "no reply from the engine");
    const rows = r.extension_sync || [];
    if (Array.isArray(r.extension_sync_status))
      state.extension_sync = r.extension_sync_status;
    // "skipped" = payload missing from the app folder: that host
    // copy is NOT at the app version, so it must not read as success.
    const bad = rows.filter((e) =>
      e.status === "error" || e.status === "skipped");
    $("update-notes").innerHTML = labelledRowsHtml(rows.map((e) => ({
      badge: e.status, title: e.name,
      text: e.detail || (e.destination || "") })));
    renderExtensions();
    $("update-status").textContent = bad.length
      ? "Some extensions could not update — see notes below."
      : rows.length
        ? "Host extensions are at the app version. Restart the " +
          "host apps to load them."
        : "No Blender / After Effects / Resolve install detected; " +
          "nothing to sync.";
  } catch (e) {
    $("update-status").textContent = "Extension sync failed: " + e.message;
  } finally { btn.disabled = false; }
});
$("update-apply").addEventListener("click", async () => {
  if (updateApplying) return;
  updateApplying = true;
  // A manual apply supersedes a pending auto-update countdown:
  // left running, it would click Apply again mid-update.
  clearInterval(countdownTimer);
  $("update-countdown").hidden = true;
  $("update-apply").disabled = true;
  $("update-check").disabled = true;
  $("update-status").textContent = "Updating (preserving your data)…";
  const r = await runJob("update-apply", {}, "upd-progress")
    .catch((e) => ({ error: e.message })) || {};
  const syncBad = (r.extension_sync || [])
    .filter((e) => e.status === "error" || e.status === "skipped");
  if (!r.updated) {
    updateApplying = false;
    $("update-apply").disabled = false;
    $("update-check").disabled = false;
  }
  if (r.updated) {
    let left = 5;
    const tick = () => {
      $("update-status").textContent =
        `Updated to v${r.version}. Restarting AMVFX in ${left}s… ` +
        "(settings, presets and models preserved)" +
        (syncBad.length
          ? ` ⚠ ${syncBad.length} host extension(s) could not ` +
            "sync — use Sync host extensions after the restart."
          : "");
      if (left-- <= 0) {
        if (window.amvfx && window.amvfx.relaunch) window.amvfx.relaunch();
        else location.reload();
        return;
      }
      setTimeout(tick, 1000);
    };
    tick();
  } else if (r.apply_blocked) {
    // Packaged build with an update waiting: the job synced
    // host extensions only. Calling that "Already up to date"
    // hid the waiting update behind a success message.
    $("update-status").textContent =
      `Update available: v${r.current} \u2192 v${r.latest}, but ` +
      `${r.apply_blocked}.` +
      (syncBad.length
        ? ` \u26a0 ${syncBad.length} host extension(s) could ` +
          "not sync — see Sync host extensions."
        : " Host extensions were synced to this version.");
  } else {
    $("update-status").textContent = r.error ||
      (syncBad.length
        ? "App is up to date, but some host extensions could not " +
          "sync: " + syncBad.map((e) => e.name).join(", ") +
          " — see Sync host extensions."
        : "Already up to date.");
  }
});
$("open-installer").addEventListener("click", () => {
  if (window.amvfx) window.amvfx.openInstaller();
});
["upd-auto", "upd-interval", "upd-countdown"].forEach((id) =>
  $(id).addEventListener("change", () => {
    // Empty boxes read as Number("") === 0: clearing the interval
    // silently saved 0 (clamped server-side to hourly checks) and
    // a failed save was an unhandled rejection with the control
    // still showing the unsaved value.
    const interval = $("upd-interval").value;
    const countdown = $("upd-countdown").value;
    if (!Number.isInteger(Number(interval)) ||
        Number(interval) < 1 || Number(interval) > 720 ||
        !Number.isInteger(Number(countdown)) ||
        Number(countdown) < 0 || Number(countdown) > 3600 ||
        interval === "" || countdown === "") {
      $("update-status").textContent =
        "Check every must be a whole number 1-720 hours and " +
        "countdown 0-3600 seconds — that change was not saved.";
      return;
    }
    const autoOn = $("upd-auto").checked;
    // Turning auto-update off must stop an already-armed
    // countdown too, not just future checks: the box kept
    // counting and applied the update the user just declined.
    if (!autoOn && !$("update-countdown").hidden) {
      clearInterval(countdownTimer);
      $("update-countdown").hidden = true;
      $("update-status").textContent =
        "Auto-update off — the pending countdown was cancelled.";
    }
    saveSettings({
      auto_update: autoOn,
      update_interval_hours: Number(interval),
      update_countdown_seconds: Number(countdown),
    }).then(() => {
      // Main only scheduled checks at boot: enabling here (or
      // changing the interval) did nothing until relaunch.
      if (window.amvfx && window.amvfx.rescheduleAutoUpdate)
        return window.amvfx.rescheduleAutoUpdate();
    }).catch((e) => {
      $("update-status").textContent =
        "Could not save auto-update settings: " + e.message;
    });
  }));

// The engine refuses update-apply while any job runs (it would
// swap the payload under it), so a countdown landing mid-Generate
// used to click Apply, eat the refusal, and lose the auto-update
// until the next check interval (up to 30 days). Defer instead:
// name the running work and retry shortly; Cancel still stops it.
// Pure helper so tests can run it under node.
function countdownDeferral(runningJobs) {
  const kinds = [...new Set((runningJobs || [])
    .filter((j) => j && j.kind && j.kind !== "update-apply")
    .map((j) => String(j.kind)))];
  return kinds.length ? kinds.join(", ") : null;
}
function startCountdown(seconds, latest) {
  clearInterval(countdownTimer);
  // A non-finite countdown never reached <= 0: the box sat at
  // "NaNs" forever and the auto-update silently never fired.
  let left = Number.isFinite(Number(seconds))
    ? Math.max(0, Math.min(3600, Math.round(Number(seconds)))) : 60;
  const box = $("update-countdown");
  box.hidden = false; goto("updates");
  let checking = false;
  let waitingFor = null;
  const tick = async () => {
    if (left > 0) {
      // A deferral set left=30 with a "waiting for <job>" note,
      // but the next tick painted the generic countdown over it
      // while the job still ran -- claiming a plain 29s to an
      // update that was actually blocked.
      $("countdown-text").textContent = waitingFor
        ? `AMVFX ${latest} update waiting — a ${waitingFor} ` +
          `job is running; it will apply when that finishes ` +
          `(checking again in ${left}s), or cancel to skip it.`
        : `AMVFX ${latest} will auto-update in ${left}s — your ` +
          `settings, custom presets, models and venv are preserved.`;
      left--;
      return;
    }
    if (checking) return;
    checking = true;
    let defer = null;
    try {
      const s = await api("GET", "/api/status");
      defer = countdownDeferral(s && s.running_jobs);
    } catch (e) { /* engine unreachable: Apply names the error */ }
    checking = false;
    if (box.hidden) return; // cancelled while checking
    if (defer) {
      waitingFor = defer;
      left = 30;
      $("countdown-text").textContent =
        `AMVFX ${latest} update waiting — a ${defer} job is ` +
        `running; it will apply when that finishes (checking ` +
        `again in 30s), or cancel to skip it.`;
      return;
    }
    clearInterval(countdownTimer); box.hidden = true;
    $("update-apply").click();
  };
  tick(); countdownTimer = setInterval(tick, 1000);
}
$("countdown-cancel").addEventListener("click", () => {
  clearInterval(countdownTimer);
  $("update-countdown").hidden = true;
  $("update-status").textContent = "Auto-update cancelled for now.";
});
if (window.amvfx && window.amvfx.onUpdateCountdown) {
  window.amvfx.onUpdateCountdown((d) => startCountdown(d.seconds, d.latest));
}
// Update-notification click (main process) lands here: show the
// section the notification was about instead of wherever the
// user happened to leave the app. Only known sections navigate.
if (window.amvfx && window.amvfx.onShowSection) {
  window.amvfx.onShowSection((section) => {
    if (document.getElementById("section-" + section)) goto(section);
  });
}

// ---- customize ----
function customizeSave(patch) {
  saveSettings(patch).catch((e) => {
    $("set-status").textContent = "Save failed: " + e.message;
  });
}
document.querySelectorAll("button[data-theme]").forEach((b) =>
  b.addEventListener("click", () => {
    const pair = THEME_ACCENTS[b.dataset.theme] || [];
    customizeSave({ theme: b.dataset.theme,
                    accent: pair[0], accent2: pair[1] });
  }));
document.querySelectorAll("button[data-accent]").forEach((b) =>
  b.addEventListener("click", () => customizeSave(
    { accent: b.dataset.accent, accent2: b.dataset.accent2 })));
// (OS reduced-motion change is handled once, guarded, beside
// syncHeroVideo above; a duplicate unguarded listener here used to
// applySettings({}) before first status arrived, consuming the
// one-time force-all and leaving Customize controls at HTML
// defaults over the saved values.)
document.querySelectorAll("button[data-nav]").forEach((b) =>
  b.addEventListener("click", () =>
    customizeSave({ nav_layout: b.dataset.nav })));
document.querySelectorAll("button[data-density]").forEach((b) =>
  b.addEventListener("click", () =>
    customizeSave({ density: b.dataset.density })));

// ---- Customize live preview (bundle 6) ----
// Hover/focus previews theme/accent/density on the preview panel
// ONLY (scoped vars on #customize-preview): the app itself changes
// on click, which saves -- so a preview can never be mistaken for
// the applied setting. Leaving restores the saved appearance.
// Colour inputs preview live too; they apply on Save, as before.
function savedAppearance() {
  const s = (state && state.settings) || {};
  return { theme: s.theme || "midnight",
    accent: s.accent || "#ff2e63", accent2: s.accent2 || "#08d9d6",
    density: s.density || "comfortable" };
}
function paintCustomizePreview(appearance, note) {
  const panel = $("customize-preview");
  if (!panel) return;
  panel.dataset.theme = appearance.theme;
  panel.dataset.densityPreview = appearance.density;
  panel.style.setProperty("--accent", appearance.accent);
  panel.style.setProperty("--accent2", appearance.accent2);
  panel.style.setProperty("--on-accent",
    onAccentColor(appearance.accent, appearance.accent2));
  panel.style.setProperty("--accent-text",
    accentTextColor(appearance.accent));
  const el = $("preview-note");
  if (el && note) el.textContent = note;
}
function restoreCustomizePreview() {
  paintCustomizePreview(savedAppearance(),
    "Saved appearance — hover or focus a theme, accent or " +
    "density to preview it here; click applies and saves it.");
}
function previewAppearance(patch, what) {
  paintCustomizePreview({ ...savedAppearance(), ...patch },
    "Previewing " + what + " — not applied yet; click to " +
    "apply and save it.");
}
document.querySelectorAll("button[data-theme]").forEach((b) => {
  const pair = THEME_ACCENTS[b.dataset.theme] || [];
  const show = () => previewAppearance(
    { theme: b.dataset.theme, accent: pair[0], accent2: pair[1] },
    "theme " + b.textContent.trim());
  b.addEventListener("mouseenter", show);
  b.addEventListener("focus", show);
  b.addEventListener("mouseleave", restoreCustomizePreview);
  b.addEventListener("blur", restoreCustomizePreview);
});
document.querySelectorAll("button[data-accent]").forEach((b) => {
  const show = () => previewAppearance(
    { accent: b.dataset.accent, accent2: b.dataset.accent2 },
    "accent " + (b.title || b.dataset.accent));
  b.addEventListener("mouseenter", show);
  b.addEventListener("focus", show);
  b.addEventListener("mouseleave", restoreCustomizePreview);
  b.addEventListener("blur", restoreCustomizePreview);
});
document.querySelectorAll("button[data-density]").forEach((b) => {
  const show = () => previewAppearance(
    { density: b.dataset.density },
    b.dataset.density + " density");
  b.addEventListener("mouseenter", show);
  b.addEventListener("focus", show);
  b.addEventListener("mouseleave", restoreCustomizePreview);
  b.addEventListener("blur", restoreCustomizePreview);
});
for (const id of ["set-accent", "set-accent2"])
  $(id).addEventListener("input", () => paintCustomizePreview(
    { ...savedAppearance(), accent: $("set-accent").value,
      accent2: $("set-accent2").value },
    "Previewing custom accents — Save customization applies " +
    "them to the whole app."));
restoreCustomizePreview();

$("set-hero-pick").addEventListener("click", async () => {
  if (!window.amvfx) return;
  const picked = await window.amvfx.pickFile("hero");
  if (picked) $("set-hero").value = picked;
});
$("set-save").addEventListener("click", async () => {
  try {
    await saveSettings({
    accent: $("set-accent").value, accent2: $("set-accent2").value,
    animations: $("set-animations").checked,
    motion: $("set-motion").value,
      hero_media: $("set-hero").value.trim(),
    });
    $("set-status").textContent =
      "Saved — kept across updates and reinstalls.";
    showToast("Customization saved", "success");
  } catch (e) {
    $("set-status").textContent = "Save failed: " + e.message;
    showToast($("set-status").textContent, "error");
  }
});
$("set-export").addEventListener("click", async () => {
  const data = await api("GET", "/api/settings/export")
    .catch((e) => ({ error: e.message }));
  if (!data || data.error || !data.settings) {
    // The error body used to be downloaded as the settings file
    // under a success message.
    $("set-status").textContent = "Export failed: " +
      ((data && data.error) || "engine returned no settings");
    return;
  }
  const blob = new Blob([JSON.stringify(data, null, 2)],
                        { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "amvfx-settings.json";
  a.click();
  URL.revokeObjectURL(a.href);
  $("set-status").textContent = "Exported settings + custom presets.";
  showToast("Exported settings + custom presets", "success");
});
$("set-import").addEventListener("click", () =>
  $("set-import-file").click());
$("set-import-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    // Import replaces settings + custom presets + custom looks
    // wholesale; preset/look imports already confirm overwrites.
    const counts = data && typeof data === "object"
      ? `${Object.keys(data.custom_presets || {}).length} custom ` +
        `preset(s) and ` +
        `${Object.keys(data.custom_looks || {}).length} custom ` +
        "look(s) in the file"
      : "this file";
    if (!confirm("Import settings? This replaces your current " +
        "settings, custom presets and custom looks with " +
        counts + ". Export first if you want a copy of the " +
        "current ones.")) {
      $("set-status").textContent = "Import cancelled — " +
        "current settings, presets and looks kept.";
      return;
    }
    const r = await api("POST", "/api/settings/import", data);
    if (!r || r.error || !r.settings)
      throw new Error((r && r.error) || "not an AMVFX export file");
    state.settings = r.settings;
    if (Array.isArray(r.custom_presets)) {
      state.custom_presets = r.custom_presets;
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
    }
    applySettings(state.settings, null); // import replaces everything
    refreshLookOptions();
    $("set-status").textContent =
      `Imported settings + ${(r.custom_presets || []).length} ` +
      "custom preset(s).";
    showToast($("set-status").textContent, "success");
  } catch (err) {
    $("set-status").textContent = "Import failed: " + err.message;
    showToast($("set-status").textContent, "error");
  }
});

// ---- hero particle loop (original canvas animation) ----
(function heroLoop() {
  const canvas = $("hero-canvas");
  const ctx = canvas.getContext("2d");
  let parts = [], last = 0, wasDrawing = false, accentRgb = null;
  let accentKey = null, cssW = 0, cssH = 0, prevW = 0, prevH = 0;
  function refreshAccents() {
    // applySettings writes the accents inline on <body>, so the
    // inline pair is a cheap change key: getComputedStyle every
    // frame forced a style recalc 60x/second for two colour strings
    // that change only when the user picks a theme/accent.
    const key = document.body.style.getPropertyValue("--accent") +
      "|" + document.body.style.getPropertyValue("--accent2");
    if (key === accentKey && accentRgb) return;
    accentKey = key;
    const cs = getComputedStyle(document.body);
    accentRgb = [
      hexToRgbTriplet(cs.getPropertyValue("--accent"), "255,46,99"),
      hexToRgbTriplet(cs.getPropertyValue("--accent2"), "8,217,214")];
  }
  function resize() {
    if (!canvas.offsetWidth || !canvas.offsetHeight) return;
    cssW = canvas.offsetWidth; cssH = canvas.offsetHeight;
    const size = heroCanvasSize(cssW, cssH, window.devicePixelRatio);
    canvas.width = size.width; canvas.height = size.height;
    // Draw in CSS pixels; the transform maps to device pixels.
    // (Setting canvas.width resets the transform, so set it after.)
    ctx.setTransform(size.scale, 0, 0, size.scale, 0, 0);
    if (parts.length && prevW && prevH) {
      // Keep the same particles across a resize (window drag, DPR
      // change): reseeding reshuffled the whole field every resize
      // event. Scale positions into the new CSS box instead.
      for (const p of parts) {
        p.x *= cssW / prevW; p.y *= cssH / prevH;
      }
    } else {
      parts = Array.from({ length: 70 }, () => ({
        x: Math.random() * cssW, y: Math.random() * cssH,
        r: Math.random() * 2.4 + .6,
        s: (Math.random() * .9 + .25) * 60, // px/second
        accent: Math.random() < .5 ? 0 : 1 }));
    }
    prevW = cssW; prevH = cssH;
    refreshAccents();
  }
  resize(); addEventListener("resize", resize);
  // Dragging the window to a monitor with different scaling changes
  // devicePixelRatio without necessarily firing resize at a new CSS
  // size; the resolution media query fires on the ratio change.
  (function watchDpr() {
    const mq = matchMedia(
      `(resolution: ${window.devicePixelRatio || 1}dppx)`);
    mq.addEventListener("change", () => { resize(); watchDpr(); },
                        { once: true });
  })();
  (function frame(now) {
    requestAnimationFrame(frame);
    const homeActive = $("section-home").classList.contains("active");
    if (document.hidden || !homeActive ||
        document.body.classList.contains("no-anim")) {
      // Clear once so reduced-motion does not freeze particles mid-air.
      if (wasDrawing) {
        ctx.clearRect(0, 0, cssW, cssH);
        wasDrawing = false;
      }
      last = 0;
      return;
    }
    if ((cssW !== canvas.offsetWidth ||
         cssH !== canvas.offsetHeight) && canvas.offsetWidth)
      resize();
    if (!parts.length) resize();
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 0.016;
    last = now;
    refreshAccents(); // follow theme/accent changes live
    ctx.clearRect(0, 0, cssW, cssH);
    for (const p of parts) {
      particleAdvance(p, dt, cssW, cssH);
      // Respawn across the CSS width: canvas.width is device
      // pixels (up to 2x), so half the wrapped particles used to
      // respawn off-canvas and the field thinned out on Retina.
      if (p.wrapped) { p.x = Math.random() * cssW; p.wrapped = false; }
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 7);
      ctx.fillStyle = `rgba(${accentRgb[p.accent]},.75)`; ctx.fill();
    }
    wasDrawing = true;
  })(performance.now());
})();

refreshStatus().then(checkUpdates).catch((e) => {
  $("home-status").textContent = "Engine not reachable: " + e.message;
});

// ---- full preview player (video file OR frame sequence) ----
function fmtTime(t) {
  if (!isFinite(t) || t < 0) t = 0;
  // Round in centiseconds so 59.999 carries to 1:00.00, not 0:60.00.
  const cs = Math.round(t * 100);
  const m = Math.floor(cs / 6000);
  const s = ((cs % 6000) / 100).toFixed(2).padStart(5, "0");
  return `${m}:${s}`;
}
// Timecode (bundle 12): HH:MM:SS:FF at the nominal (rounded)
// rate -- 23.976 counts at 24, 29.97 at 30, non-drop -- so the
// readout matches how editors label frames. Frame is 0-based
// (first frame = 00:00:00:00); the frame count beside it is
// 1-based for humans. Pure helpers, node-tested.
function nominalFps(fps) {
  const rate = Number(fps);
  if (!isFinite(rate) || rate <= 0 || rate > 240) return 24;
  return Math.max(1, Math.round(rate));
}
function formatTimecode(frame, fps) {
  const nominal = nominalFps(fps);
  let f = Math.max(0, Math.floor(Number(frame) || 0));
  const ff = f % nominal; f = Math.floor(f / nominal);
  const ss = f % 60; f = Math.floor(f / 60);
  const mm = f % 60, hh = Math.floor(f / 60);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(hh)}:${pad(mm)}:${pad(ss)}:${pad(ff)}`;
}
function formatFps(fps) {
  const rate = Number(fps);
  if (!isFinite(rate) || rate <= 0) return "24";
  return String(Math.round(rate * 1000) / 1000);
}
// Seeking to exactly `duration` is seeking PAST the last frame:
// the element fires `ended`, so with Loop checked (the default)
// dragging the playhead to the end — or pressing End / stepping
// past the last frame — instantly restarted the clip at 0 under
// the user's hand, and the readout showed a frame one past the
// end. Land half a frame before the end instead: safely inside
// the last frame's interval even when the container rounds the
// duration. Pure helpers so tests can run them under node.
function lastFrameTime(duration, fps) {
  const dur = Number(duration), rate = Number(fps);
  if (!isFinite(dur) || dur <= 0) return 0;
  const sane = isFinite(rate) && rate > 0 && rate <= 240 ? rate : 24;
  return Math.max(0, dur - 0.5 / sane);
}
function videoSeekTime(frac, duration, fps) {
  const dur = Number(duration);
  if (!isFinite(dur) || dur <= 0) return 0;
  const f = Math.max(0, Math.min(1, Number(frac) || 0));
  return Math.min(f * dur, lastFrameTime(dur, fps));
}
function videoFrameAt(time, duration, fps) {
  const rate = Number(fps);
  const sane = isFinite(rate) && rate > 0 && rate <= 240 ? rate : 24;
  let frame = Math.floor(Math.max(0, Number(time) || 0) * sane);
  const dur = Number(duration);
  if (isFinite(dur) && dur > 0)
    frame = Math.min(frame, Math.max(1, Math.round(dur * sane)) - 1);
  return frame;
}
// A clip the browser cannot decode used to sit as a silent black
// player under a "Previewing/Loaded" status. Name the MediaError
// and the fix (MDN MediaError.code: 1 aborted, 2 network,
// 3 decode, 4 src not supported). Code 1 is the user/new pick
// interrupting the fetch — not a failure to report.
function mediaErrorMessage(code) {
  switch (Number(code)) {
    case 1: return "";
    case 2: return "Preview could not load the clip (network/" +
      "engine unreachable) — check the AMVFX engine is running, " +
      "then pick the clip again.";
    case 3: return "Preview could not decode this clip — the " +
      "file may be corrupt; re-export it and pick it again.";
    case 4: return "Preview cannot play this clip's codec/" +
      "container in the browser — Generate may still handle it " +
      "via ffmpeg, or convert it to MP4 (H.264) to preview it.";
    default: return "Preview could not load this clip — pick " +
      "it again, or convert it to MP4 (H.264).";
  }
}
// Sequence playback is deadline-based, not interval-counted: the
// old setInterval(1000/(fps*speed)) added each frame's fileUrl +
// decode latency on top of the interval, so a 24fps sequence (and
// especially 2x/4x, where the interval is 10-20ms) played visibly
// slower than the speed on the button and drifted further behind
// the longer it ran. Anchor at (frame, wall time) and compute the
// frame due now, skipping stale frames to catch up. Pure helper
// so tests can run it under node. Returns -1 when a non-looping
// sequence has run past its last frame.
function sequenceDueFrame(anchorFrame, elapsedMs, fps, speed, count, loop) {
  const n = Math.floor(Number(count));
  if (!isFinite(n) || n < 1) return -1;
  const rate = Number(fps), spd = Number(speed);
  const frameMs = 1000 / ((isFinite(rate) && rate > 0 ? rate : 24) *
                          (isFinite(spd) && spd > 0 ? spd : 1));
  const steps = Math.max(0, Math.floor((Number(elapsedMs) || 0) / frameMs));
  const total = Math.max(0, Math.floor(Number(anchorFrame) || 0)) + steps;
  if (total < n) return total;
  return loop ? total % n : -1;
}
class Player {
  constructor(prefix, onFrame) {
    this.pre = prefix; this.onFrame = onFrame || (() => {});
    this.mode = "none"; this.frames = []; this.fps = 24;
    this.fpsKnown = false;
    this.frame = 0; this.playing = false; this.timer = null;
    this.scrubbing = false;
    this.loadToken = 0;
    this.wave = null; this.waveToken = 0;
    this.video = $(prefix + "-video");
    this.img = $(prefix + "-frame");
    this.overlay = $(prefix + "-overlay");
    this.seek = $(prefix + "-seek");
    this.bind();
  }
  bind() {
    const p = this.pre;
    $(p + "-play").addEventListener("click", () => this.toggle());
    // Shift-click steps 10, as the button titles have always
    // promised (the click handler used to ignore the modifier).
    $(p + "-prev").addEventListener("click",
      (e) => this.step(e.shiftKey ? -10 : -1));
    $(p + "-next").addEventListener("click",
      (e) => this.step(e.shiftKey ? 10 : 1));
    const back10 = $(p + "-back10"), fwd10 = $(p + "-fwd10");
    if (back10) back10.addEventListener("click",
      () => this.step(-10));
    if (fwd10) fwd10.addEventListener("click",
      () => this.step(10));
    $(p + "-speed").addEventListener("change", (e) => {
      this.speed = Number(e.target.value);
      this.video.playbackRate = this.speed;
      if (this.playing && this.mode === "sequence") this.playSeq();
    });
    this.speed = 1;
    $(p + "-mute").addEventListener("click", () => this.toggleMute());
    const volume = $(p + "-volume");
    if (volume) {
      volume.addEventListener("input", () =>
        this.setVolume(Number(volume.value) / 100));
      this.applyStoredVolume();
    }
    const waveCanvas = $(p + "-waveform");
    if (waveCanvas) waveCanvas.addEventListener("click", (e) => {
      const rect = waveCanvas.getBoundingClientRect();
      if (!rect.width) return;
      const frac = Math.min(1, Math.max(0,
        (e.clientX - rect.left) / rect.width));
      if (this.mode === "video" && this.video.duration)
        this.video.currentTime =
          videoSeekTime(frac, this.video.duration, this.fps);
      else if (this.mode === "sequence" && this.frames.length)
        this.seekFrame(Math.round(frac *
          (this.frames.length - 1)));
    });
    $(p + "-full").addEventListener("click", () => this.fullscreen());
    document.addEventListener("fullscreenchange", () => {
      const on = document.fullscreenElement === $(p + "-player");
      const btn = $(p + "-full");
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      btn.title = on ? "Exit fullscreen (F)" : "Fullscreen (F)";
    });
    this.seek.addEventListener("input", () => {
      // While scrubbing, playback sync must not repaint the thumb
      // under the user's pointer (timeupdate/showFrame both set
      // seek.value, fighting the drag and quantising the target).
      this.scrubbing = true;
      const frac = Number(this.seek.value) / 1000;
      if (this.mode === "video" && this.video.duration) {
        this.video.currentTime =
          videoSeekTime(frac, this.video.duration, this.fps);
      } else if (this.mode === "sequence" && this.frames.length) {
        this.showFrame(Math.floor(frac * (this.frames.length - 1)));
        // Deadline playback anchors at play start: scrubbing
        // without re-anchoring snapped back to the pre-scrub due
        // frame on the next tick.
        if (this.playing) this.playSeq();
      }
    });
    this.seek.addEventListener("change", () => {
      this.scrubbing = false;
      if (this.mode === "video") this.syncVideo();
      else if (this.mode === "sequence" && this.frames.length)
        this.showFrame(this.frame);
    });
    this.video.addEventListener("timeupdate", () => this.syncVideo());
    // Playback state comes from the element, not only from our
    // own buttons: a pause the player did not initiate (media
    // keys, OS interruption, ended-then-loop race) left the
    // button showing ⏸ over a stopped clip, and Space then
    // "paused" an already-paused clip instead of resuming.
    // MDN: play/pause fire when the paused state actually flips.
    this.video.addEventListener("play", () => {
      if (this.mode === "video") this.setPlaying(true);
    });
    this.video.addEventListener("pause", () => {
      if (this.mode === "video") this.setPlaying(false);
    });
    // volumechange covers muted flips from anywhere, so the
    // mute button can never disagree with the element.
    this.video.addEventListener("volumechange", () => this.syncMute());
    this.video.addEventListener("loadedmetadata", () => this.syncVideo());
    this.video.addEventListener("ended", () => {
      if ($(p + "-loop").checked) {
        this.video.currentTime = 0;
        // play() returns a promise; a rejected restart (interrupted
        // by a new pick/pause) must not leave the button showing
        // "playing" over a stopped clip, or an unhandled rejection.
        const restarted = this.video.play();
        if (restarted && restarted.catch)
          restarted.catch(() => this.setPlaying(false));
      } else this.setPlaying(false);
    });
    // A corrupt/missing sequence frame painted a broken-image
    // icon under a normal frame readout (the video path names its
    // decode failures; the sequence path said nothing) and
    // playback kept stepping over it. Name the frame and pause.
    this.img.addEventListener("error", () => {
      if (this.mode !== "sequence" || !this.img.getAttribute("src"))
        return;
      this.pause();
      const status = $(this.pre + "-status");
      if (status) status.textContent =
        `Preview frame ${this.frame + 1} of ${this.frames.length} ` +
        "could not load — the file may be missing or corrupt; " +
        "re-generate the job or pick another folder.";
    });
    // A relight overlay that fails to load painted a broken-image
    // glyph over the clip while the status still claimed a live
    // preview. Hide it and name the fix; the next successful
    // live-relight frame re-shows it.
    this.overlay.addEventListener("error", () => {
      if (!this.overlay.getAttribute("src")) return;
      this.overlay.hidden = true;
      const status = $(this.pre + "-status");
      if (status) status.textContent =
        "Live relight preview image could not load — the preview " +
        "file may have been moved or deleted; move a light slider " +
        "to render it again.";
    });
    this.video.addEventListener("click", () => {
      const stage = $(this.pre + "-stage");
      if (stage && Date.now() <
          (stage._zoomSuppressClickUntil || 0)) return;
      this.toggle();
    });
    this.video.addEventListener("error", () => {
      // Ignore errors from clear()/loadVideo() unloading the old
      // clip (no src, or no longer in video mode); only a failure
      // of the clip actually on screen is named.
      if (this.mode !== "video" ||
          !this.video.getAttribute("src")) return;
      const msg = mediaErrorMessage(
        this.video.error && this.video.error.code);
      if (!msg) return;
      this.setPlaying(false);
      const status = $(this.pre + "-status");
      if (status) status.textContent = msg;
    });
  }
  resetReadout() {
    this.seek.value = 0;
    this.seek.setAttribute("aria-valuetext",
      "timecode 00:00:00:00 of 00:00:00:00, frame 0");
    $(this.pre + "-time").textContent =
      "00:00:00:00 / 00:00:00:00 · frame 0";
  }
  setPlaying(on) {
    this.playing = on;
    const btn = $(this.pre + "-play");
    btn.textContent = on ? "⏸" : "▶";
    // The glyph alone left assistive tech with the static
    // "Play or pause" label and no state; name the action the
    // button will take next, like mute/fullscreen already do.
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.setAttribute("aria-label", on ? "Pause" : "Play");
    btn.title = on ? "Pause (Space)" : "Play (Space)";
  }
  applyStoredVolume() {
    let stored = null;
    try { stored = localStorage.getItem("amvfx-volume"); }
    catch (e) { stored = null; }
    const frac = stored === null ? 1 : Number(stored);
    if (Number.isFinite(frac))
      this.video.volume = Math.min(1, Math.max(0, frac));
    this.syncMute();
  }
  setVolume(frac) {
    const value = Math.min(1, Math.max(0, Number(frac) || 0));
    this.video.volume = value;
    if (value > 0) this.video.muted = false;
    try { localStorage.setItem("amvfx-volume", String(value)); }
    catch (e) { /* private mode: volume still applies now */ }
    if (this.mode !== "video") {
      const status = $(this.pre + "-status");
      if (status) status.textContent = this.mode === "sequence"
        ? "Frame sequences are silent — volume " +
          Math.round(value * 100) + "% is saved for the next " +
          "video clip."
        : "Volume " + Math.round(value * 100) +
          "% saved — it applies when a video clip is loaded.";
    }
    this.syncMute();
  }
  async loadWaveform(body) {
    // Measured peaks from the engine (bundle 18); a job/path
    // with no audio gets the named note, never fake silence.
    const token = ++this.waveToken;
    const host = $(this.pre + "-audio-wave");
    const note = $(this.pre + "-waveform-note");
    if (!host) return;
    try {
      const r = await api("POST", "/api/audio/waveform",
        { ...body, buckets: 480 });
      if (token !== this.waveToken) return;
      this.wave = r && r.has_audio ? r : null;
      host.hidden = false;
      if (note) note.textContent = (r && r.note) || "";
      if (this.wave && this.mode === "sequence" && note)
        note.textContent += " Sequence preview is silent — " +
          "the waveform is a sync reference; video renders " +
          "carry this audio.";
      this.drawWaveform();
    } catch (e) {
      if (token !== this.waveToken) return;
      this.wave = null;
      host.hidden = false;
      if (note) note.textContent =
        "Audio waveform unavailable: " + e.message;
      this.drawWaveform();
    }
  }
  clearWaveform() {
    ++this.waveToken;
    this.wave = null;
    const host = $(this.pre + "-audio-wave");
    if (host) host.hidden = true;
  }
  drawWaveform() {
    const canvas = $(this.pre + "-waveform");
    if (!canvas || !canvas.getContext) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const W = canvas.width, H = canvas.height, mid = H / 2;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "rgba(127,127,127,0.35)";
    ctx.fillRect(0, mid, W, 1);
    if (this.wave && this.wave.buckets) {
      const n = this.wave.buckets;
      ctx.fillStyle = "#7fc4ff";
      for (let i = 0; i < n; i++) {
        const x = i / n * W;
        const top = mid - (this.wave.max[i] || 0) * (mid - 2);
        const bottom = mid - (this.wave.min[i] || 0) * (mid - 2);
        ctx.fillRect(x, top, Math.max(1, W / n - 0.5),
                     Math.max(1, bottom - top));
      }
    }
    let frac = null;
    if (this.mode === "video" && this.video.duration)
      frac = this.video.currentTime / this.video.duration;
    else if (this.mode === "sequence" && this.frames.length > 1)
      frac = this.frame / (this.frames.length - 1);
    if (frac !== null && Number.isFinite(frac)) {
      ctx.fillStyle = "#ffb347";
      ctx.fillRect(Math.min(W - 2, Math.max(0, frac * W)),
                   0, 2, H);
    }
  }
  syncMute() {
    const btn = $(this.pre + "-mute");
    const volume = $(this.pre + "-volume");
    if (volume && document.activeElement !== volume)
      volume.value = Math.round(this.video.volume * 100);
    const volumeOut = $(this.pre + "-volume-value");
    if (volumeOut) volumeOut.textContent =
      Math.round(this.video.volume * 100) + "%" +
      (this.video.muted ? " (muted)" : "");
    btn.textContent = this.video.muted ? "🔇" : "🔊";
    btn.setAttribute("aria-pressed",
                     this.video.muted ? "true" : "false");
    btn.title = this.video.muted ? "Unmute (M)" : "Mute (M)";
    btn.setAttribute("aria-label",
                     this.video.muted ? "Unmute" : "Mute");
  }
  async loadVideo(path, fps) {
    const token = ++this.loadToken;
    clearTimeout(this.timer); this.setPlaying(false);
    this.mode = "video"; this.frames = [];
    // Reset synchronously: the old clip kept playing (only the
    // button said paused) and its frame/seek/readout stayed live
    // until the new metadata arrived — live relight rendered the
    // PREVIOUS clip's frame over the new clip at frame 0.
    // Removing src alone does not unload it (HTML spec), so
    // load() too; the error handler ignores the no-src state.
    this.frame = 0; this.scrubbing = false;
    // A new clip starts fitted: last clip's zoom/pan on a
    // different aspect reads as a broken, cropped preview.
    if (this.pre === "rel" &&
        typeof resetPreviewZoom === "function")
      resetPreviewZoom("rel");
    this.video.pause();
    this.video.removeAttribute("src");
    this.video.load();
    this.resetReadout();
    // Frame stepping/readout need the clip's real rate; never keep
    // the previous clip's. Unknown rate falls back to 24 and the
    // readout marks the frame number approximate until probed.
    const sane = Number(fps);
    this.fpsKnown = isFinite(sane) && sane > 0 && sane <= 240;
    this.fps = this.fpsKnown ? sane : 24;
    this.img.hidden = true; this.overlay.hidden = true;
    this.video.hidden = false;
    $(this.pre + "-empty").hidden = true;
    const url = await fileUrl(path);
    if (token !== this.loadToken) return; // a newer pick won
    this.video.src = url;
    this.video.playbackRate = this.speed;
    this.applyStoredVolume();
    this.video.play().then(() => this.setPlaying(true))
      .catch(() => this.setPlaying(false));
  }
  clear() {
    // A failed/empty job load must not keep the previous clip (or its
    // relit overlay) on screen while the path points elsewhere.
    ++this.loadToken;
    clearTimeout(this.timer); this.setPlaying(false);
    this.scrubbing = false;
    if (this.pre === "rel" &&
        typeof resetPreviewZoom === "function")
      resetPreviewZoom("rel");
    this.mode = "none"; this.frames = []; this.frame = 0;
    this.fpsKnown = false;
    this.video.pause(); this.video.removeAttribute("src");
    this.video.load(); // actually unload, not just hide
    this.video.hidden = true;
    this.img.hidden = true; this.overlay.hidden = true;
    $(this.pre + "-empty").hidden = false;
    this.clearWaveform();
    this.resetReadout();
  }
  async loadSequence(frames, fps) {
    if (!frames || !frames.length) { this.clear(); return; }
    ++this.loadToken;
    clearTimeout(this.timer); this.setPlaying(false);
    this.scrubbing = false; // a drag on the old clip is over
    if (this.pre === "rel" &&
        typeof resetPreviewZoom === "function")
      resetPreviewZoom("rel");
    this.mode = "sequence"; this.frames = frames || [];
    const saneFps = Number(fps);
    this.fpsKnown = isFinite(saneFps) && saneFps > 0 && saneFps <= 240;
    this.fps = this.fpsKnown ? saneFps : 24;
    // Unload, not just pause+hide: the old clip stayed buffered
    // (and its audio graph alive) behind the sequence.
    this.video.hidden = true; this.video.pause();
    this.video.removeAttribute("src"); this.video.load();
    this.overlay.hidden = true; // previous job's relit frame is stale
    this.img.hidden = false;
    $(this.pre + "-empty").hidden = this.frames.length > 0;
    await this.showFrame(0);
  }
  // External seeks (waveform, timeline ruler/markers, CC frame
  // sync) called showFrame directly: deadline playback kept its
  // old anchor, so the next tick computed the due frame from
  // before the seek and snapped the playhead back -- the seek
  // looked broken. Seek = show + re-anchor when playing.
  seekFrame(i) {
    const pending = this.showFrame(i);
    if (this.playing && this.mode === "sequence") this.playSeq();
    return pending;
  }
  async showFrame(i) {
    if (!this.frames.length) return;
    this.frame = Math.max(0, Math.min(i, this.frames.length - 1));
    const token = this.loadToken, wanted = this.frame;
    const url = await fileUrl(this.frames[wanted]);
    if (token !== this.loadToken || wanted !== this.frame) return;
    this.img.src = url;
    if (!this.scrubbing) this.seek.value = this.frames.length > 1
      ? Math.round(1000 * this.frame / (this.frames.length - 1)) : 0;
    const approx = this.fpsKnown ? "" : "~";
    $(this.pre + "-time").textContent =
      `${approx}${formatTimecode(this.frame, this.fps)} / ` +
      `${approx}${formatTimecode(this.frames.length, this.fps)}` +
      ` · frame ${this.frame + 1}/${this.frames.length} · ` +
      `${approx}${formatFps(this.fps)} fps`;
    $(this.pre + "-time").title =
      `${fmtTime(this.frame / this.fps)} / ` +
      `${fmtTime(this.frames.length / this.fps)} elapsed · ` +
      "timecode HH:MM:SS:FF" +
      (this.fpsKnown ? "" : " (rate estimated until probed)");
    // The seek slider's raw value is 0-1000; without valuetext a
    // screen reader announces that number, not the time/frame.
    this.seek.setAttribute("aria-valuetext",
      `timecode ${formatTimecode(this.frame, this.fps)} of ` +
      `${formatTimecode(this.frames.length, this.fps)}, frame ` +
      `${this.frame + 1} of ${this.frames.length}`);
    this.drawWaveform();
    this.onFrame(this.frame);
  }
  syncVideo() {
    if (this.mode !== "video") return;
    const v = this.video;
    if (v.duration && !this.scrubbing)
      this.seek.value = Math.round(1000 * v.currentTime / v.duration);
    const frame = videoFrameAt(v.currentTime, v.duration, this.fps);
    const total = isFinite(v.duration) && v.duration > 0
      ? Math.max(1, Math.round(v.duration * this.fps)) : 0;
    const approx = this.fpsKnown ? "" : "~";
    $(this.pre + "-time").textContent =
      `${approx}${formatTimecode(frame, this.fps)} / ` +
      `${approx}${formatTimecode(total, this.fps)} · frame ` +
      `${frame + 1}${total ? "/" + total : ""} · ` +
      `${approx}${formatFps(this.fps)} fps`;
    $(this.pre + "-time").title =
      `${fmtTime(v.currentTime)} / ${fmtTime(v.duration)} ` +
      "elapsed · timecode HH:MM:SS:FF" +
      (this.fpsKnown ? "" : " (rate estimated until probed)");
    this.seek.setAttribute("aria-valuetext",
      `timecode ${formatTimecode(frame, this.fps)} of ` +
      `${formatTimecode(total, this.fps)}, frame ` +
      (this.fpsKnown ? frame + 1 : "about " + (frame + 1)) +
      (total ? ` of ${total}` : ""));
    this.drawWaveform();
    if (frame !== this.frame) { this.frame = frame; this.onFrame(frame); }
  }
  playSeq() {
    clearTimeout(this.timer);
    // Re-anchor on every (re)start, incl. speed changes, so the
    // deadline math above measures from the frame on screen now.
    const anchorFrame = this.frame, anchorTime = performance.now();
    const tick = () => {
      if (!this.playing || this.mode !== "sequence") return;
      const due = sequenceDueFrame(anchorFrame,
        performance.now() - anchorTime, this.fps, this.speed,
        this.frames.length, $(this.pre + "-loop").checked);
      if (due < 0) {
        // Ran past the end (incl. a hidden/throttled window):
        // land on the last frame, then stop — never freeze
        // mid-clip claiming to play.
        if (this.frame !== this.frames.length - 1)
          this.showFrame(this.frames.length - 1);
        this.pause();
        return;
      }
      if (due !== this.frame) this.showFrame(due);
      // Wake for the next frame boundary, not a fixed interval
      // after this tick's work, so latency cannot accumulate.
      const frameMs = 1000 / (this.fps * this.speed);
      const elapsed = performance.now() - anchorTime;
      const wait = Math.max(1,
        (Math.floor(elapsed / frameMs) + 1) * frameMs - elapsed);
      this.timer = setTimeout(tick, wait);
    };
    this.timer = setTimeout(tick, 1000 / (this.fps * this.speed));
  }
  pause() {
    clearTimeout(this.timer);
    if (this.mode === "video") this.video.pause();
    this.setPlaying(false);
  }
  toggle() {
    if (this.playing) { this.pause(); return; }
    if (this.mode === "video") {
      this.video.play().then(() => this.setPlaying(true))
        .catch(() => this.setPlaying(false));
      return;
    }
    if (this.mode !== "sequence" || this.frames.length < 2) return;
    // At the last frame Play used to start the timer only for it
    // to pause again on the first tick - no replay without
    // scrubbing back first. Video play() after ended restarts
    // from the beginning; match it.
    if (this.frame >= this.frames.length - 1) this.showFrame(0);
    this.playSeq();
    this.setPlaying(true);
  }
  toggleMute() {
    // Mute flipped the hidden <video> even in sequence/none mode,
    // where there is no audio: nothing audible changed, but the
    // next video clip opened silently muted with no memory of
    // why. Say so instead of arming a surprise.
    if (this.mode !== "video") {
      const status = $(this.pre + "-status");
      if (status) status.textContent = this.mode === "sequence"
        ? "Frame sequences have no audio to mute — mute applies " +
          "when a video clip is loaded."
        : "Load a video clip first — there is no audio to mute yet.";
      return;
    }
    this.video.muted = !this.video.muted;
    this.syncMute();
  }
  toggleLoop() {
    const box = $(this.pre + "-loop");
    box.checked = !box.checked;
  }
  fullscreen() {
    // Toggle, don't just enter: pressing F / the button again while
    // fullscreen used to re-request fullscreen on the already-full
    // element and drop the rejected promise on the floor. A denied
    // request (no user activation, platform policy) says so in the
    // section status instead of silently doing nothing.
    const el = $(this.pre + "-player");
    const fail = (e) => {
      const status = $(this.pre + "-status");
      if (status) status.textContent =
        "Fullscreen unavailable (" + (e && e.message ? e.message : e) +
        ") — maximise the AMVFX window instead.";
    };
    try {
      const pending = document.fullscreenElement
        ? document.exitFullscreen()
        : (el.requestFullscreen ? el.requestFullscreen() : null);
      if (pending && pending.catch) pending.catch(fail);
      else if (!pending && !document.fullscreenElement)
        fail(new Error("not supported here"));
    } catch (e) { fail(e); }
  }
  step(delta) {
    this.pause();
    if (this.mode === "sequence") this.showFrame(this.frame + delta);
    else if (this.mode === "video") {
      // End / stepping past the last frame lands ON the last frame,
      // matching the sequence player — not at `duration`, which is
      // past it and fires `ended` (loop-restarting the clip).
      const cap = isFinite(this.video.duration)
        ? lastFrameTime(this.video.duration, this.fps) : Infinity;
      this.video.currentTime = Math.min(cap, Math.max(0,
        this.video.currentTime + delta / this.fps));
    }
  }
}

const genPlayer = new Player("gen");
let relightBusy = false, relightQueued = false;
// Live-relight failures were swallowed whole ("keep playing"), so a
// job with missing/corrupt passes just never previewed and nothing
// said why. Surface each distinct failure once per job; a success
// (or a job switch) re-arms it.
let lastLiveRelightError = "";
function noteLiveRelightError(job, message) {
  const key = job + "\n" + message;
  if (key === lastLiveRelightError) return;
  lastLiveRelightError = key;
  if ($("rel-job").value.trim() === job.trim())
    $("rel-status").textContent =
      "Live relight preview unavailable: " + message +
      " — fix that, or render the full clip to see the same error.";
}
let relHoldBefore = false;
function setRelHoldBefore(on) {
  relHoldBefore = !!on;
  const overlay = $("rel-overlay");
  const btn = $("rel-hold-before");
  if (btn) {
    btn.setAttribute("aria-pressed", String(relHoldBefore));
    btn.textContent = relHoldBefore
      ? "Before (held)" : "Hold: before";
  }
  if (!overlay) return;
  if (relHoldBefore && !overlay.getAttribute("src")) {
    $("rel-status").textContent = "No relit preview yet — " +
      "pick a job and let Live paint a frame, then hold " +
      "to compare against the source.";
    return;
  }
  // Source frame/video sits under the relit overlay: hiding
  // the overlay IS the before view, no re-render needed.
  overlay.hidden = relHoldBefore;
}
async function liveRelight() {
  if (!$("rel-live").checked || !$("rel-job").value) return;
  if (relightBusy) { relightQueued = true; return; }
  relightBusy = true;
  const wantedJob = $("rel-job").value, wantedFrame = relPlayer.frame;
  try {
    const r = await api("POST", "/api/relight-frame", {
      job_dir: wantedJob, frame: wantedFrame,
      preview_width: previewWidthFor(relLightDragging),
      settings: sliderSettings(),
      ...(relightSoloLight
        ? { solo_light: relightSoloLight } : {}) });
    // Drop a response for a job/frame the user has already left --
    // applying it would paint the old job's relight over the new clip.
    const stillCurrent = $("rel-job").value === wantedJob &&
      relPlayer.frame === wantedFrame && $("rel-live").checked;
    if (r.error) noteLiveRelightError(wantedJob, r.error);
    else if (r.path) lastLiveRelightError = "";
    // A clamped preview frame (player past the job's end) is named,
    // not silently shown as the frame that was asked for.
    if (!r.error && r.warnings && r.warnings.length && stillCurrent)
      $("rel-status").textContent =
        "Live relight preview: " + r.warnings.join("; ") + ".";
    if (r.path && stillCurrent) {
      relPlayer.overlay.src =
        (await fileUrl(r.path)) + "&t=" + Date.now();
      relPlayer.overlay.onload = () =>
        drawRelightScopes(relPlayer.overlay);
      if ($("rel-job").value === wantedJob &&
          relPlayer.frame === wantedFrame)
        relPlayer.overlay.hidden = relHoldBefore;
    } else if (r.path && !stillCurrent) {
      relightQueued = true; // render the frame actually on screen
    }
  } catch (e) { noteLiveRelightError(wantedJob, e.message); }
  relightBusy = false;
  if (relightQueued) { relightQueued = false; liveRelight(); }
}
const relPlayer = new Player("rel", () => {
  if (typeof studioSyncFromRelight === "function")
    studioSyncFromRelight();
  // A playhead move synced FROM Color Correction must not also
  // fire a live-relight render per graded frame; entering
  // Relight renders the synced frame (see goto).
  if (bundle23.suppressRelightRender) {
    bundle23.relightSyncDirty = true;
    return;
  }
  liveRelight();
});
sectionPlayers = { generate: genPlayer, relight: relPlayer,
  timeline: relPlayer };
// Page Visibility (MDN): a hidden/minimised window is not being
// watched, so preview playback pauses there too — the hero video
// already did, but the players kept rendering live-relight frames
// through the engine (throttled timers, still one render a second)
// and playing audio. No auto-resume on return: the note in the
// section status says where it stopped and Play resumes in place.
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    pauseOffscreenPlayers(null, "the AMVFX window was hidden");
    if (typeof ccPausePlayback === "function")
      ccPausePlayback("the AMVFX window was hidden");
  }
});
// Relight slider value readouts: the sliders alone hid the exact
// azimuth/elevation/intensity being rendered, so matching a look
// across sessions meant guessing. Each range gets a numeric output
// (degrees where the control is an angle), kept in sync on load and
// on every input, including drag-the-light (it dispatches "input").
const RELIGHT_SLIDERS = ["rel-az", "rel-el", "rel-int", "rel-cel",
  "rel-spec", "rel-shadow", "rel-glow", "rel-gobo-strength",
  "rel-gobo-angle", "rel-gobo-scale", "rel-gobo-softness",
  "rel-rays", "rel-rays-falloff", "rel-cone",
  "rel-shadow-tint-strength",
  "rel-end-az", "rel-end-el",
  "rel-end-int", "rel-mid-at", "rel-mid-az", "rel-mid-el",
  "rel-mid-int"];
function syncSliderValue(id) {
  const input = $(id), out = $(id + "-value");
  if (!input || !out) return;
  const deg = /-(az|el|angle)$/.test(id);
  out.textContent = deg ? Math.round(Number(input.value)) + "\u00b0"
    : String(Number(input.value));
}
RELIGHT_SLIDERS.forEach((id) => {
  syncSliderValue(id);
  $(id).addEventListener("input", () => syncSliderValue(id));
});

let liveTimer = null;
// Gobo / god-rays / shadow-tint feed sliderSettings but were not
// live-wired: dragging them changed nothing until another slider
// moved, and their readouts never synced.
["rel-az", "rel-el", "rel-int", "rel-color", "rel-cel", "rel-spec",
 "rel-shadow", "rel-glow", "rel-style", "rel-gobo",
 "rel-gobo-strength", "rel-gobo-angle", "rel-gobo-scale",
 "rel-gobo-softness", "rel-gobo-image", "rel-rays",
 "rel-rays-falloff", "rel-cone", "rel-shadow-tint",
 "rel-shadow-tint-strength",
 "rel-anim", "rel-end-az",
 "rel-end-el", "rel-end-int", "rel-end-color", "rel-easing", "rel-anim-loop",
 "rel-mid", "rel-mid-at", "rel-mid-az", "rel-mid-el", "rel-mid-int",
 "rel-mid-color"].forEach((id) => {
  const queue = () => {
    if (typeof relNoteEdit === "function") relNoteEdit();
    clearTimeout(liveTimer); liveTimer = setTimeout(liveRelight, 20);
  };
  $(id).addEventListener("input", queue);
  // Selects/colour/text commit on change in some engines.
  if (["rel-gobo", "rel-gobo-image", "rel-shadow-tint",
       "rel-style"].includes(id))
    $(id).addEventListener("change", queue);
});

// Drag-the-light: a sun handle over the relight preview. Horizontal
// position = key azimuth (0-360), vertical = elevation (-60..90, top
// is high). Dragging drives the same sliders, so live relight, saved
// presets and renders all see one source of truth.
let relLightDragging = false;
const lightHandle = $("rel-light-handle");
function lightHandlePos(azimuth, elevation, radius) {
  // Clamp the painted handle inside the stage: at azimuth 0/360
  // or elevation 90 half the sun (and its label) used to clip
  // under the player's overflow:hidden, ungrabbable at the edge.
  // The drag mapping itself stays exact azimuth/elevation.
  // Bundle 12: map through the preview zoom so the sun rides the
  // zoomed image instead of staying at its fit position while the
  // character moves under it (setLightFromPointer inverts this).
  const fx = Math.min(100, Math.max(0, azimuth / 360 * 100));
  const fy = Math.min(100, Math.max(0,
    (90 - elevation) / 150 * 100));
  const z = typeof relPreviewZoom !== "undefined"
    ? relPreviewZoom : { scale: 1, panX: 0, panY: 0 };
  const x = 50 + (fx - 50) * z.scale;
  const y = 50 + (fy - 50) * z.scale;
  const px = (v) => v >= 0 ? `+ ${v}px` : `- ${-v}px`;
  const zoomed = z.scale !== 1 || z.panX || z.panY;
  return {
    left: zoomed
      ? `clamp(${radius}px, calc(${x}% ${px(z.panX)}), ` +
        `calc(100% - ${radius}px))`
      : `clamp(${radius}px, ${x}%, calc(100% - ${radius}px))`,
    top: zoomed
      ? `clamp(${radius}px, calc(${y}% ${px(z.panY)}), ` +
        `calc(100% - ${radius}px))`
      : `clamp(${radius}px, ${y}%, calc(100% - ${radius}px))`,
    x, y };
}
function placeLightHandleLabel(btn, x, y, stagger) {
  // Label chip flips inward at the stage edges and staggers
  // when several lights share (nearly) one position, so names
  // never stack into an unreadable pile.
  btn.classList.toggle("label-left", x > 82);
  btn.classList.toggle("label-right", x < 18);
  btn.classList.toggle("label-below", y < 16);
  btn.dataset.labelStagger = String(stagger || 0);
}
function selectLight(name, openInspector) {
  relightSelectedLight = name;
  renderLightList(); // also syncs the inspector + toolbar chip
  syncLightHandle();
  if (openInspector &&
      typeof selectRelightStage === "function" &&
      $("rel-tool-tabs")) {
    // Clicking a handle while another tools tab is up left the
    // inspector for the newly selected light hidden.
    selectRelightStage("lights");
    const body = groupBody("lights", "Light list");
    const group = body && body.closest(".rel-tool-group");
    if (group) group.open = true;
  }
}
function syncLightHandle() {
  const az = Number($("rel-az").value), el = Number($("rel-el").value);
  const pos = lightHandlePos(az, el, 21);
  lightHandle.style.left = pos.left;
  lightHandle.style.top = pos.top;
  const key = ensureRelightLights()
    .find((l) => l.name === "key");
  const off = key && !key.enabled;
  lightHandle.style.opacity = off ? "0.35" : "1";
  const label = lightHandle.querySelector(".light-handle-label");
  if (label) label.textContent = off ? "key · off" : "key";
  placeLightHandleLabel(lightHandle, pos.x, pos.y, 0);
  lightHandle.title =
    `Key light${off ? " (disabled)" : ""}: azimuth ` +
    `${Math.round(az)}°, elevation ${Math.round(el)}°` +
    " — drag to move it";
  lightHandle.setAttribute("aria-label", lightHandle.title);
  lightHandle.setAttribute("aria-valuetext",
    `azimuth ${Math.round(az)} degrees, elevation ${Math.round(el)} degrees`);
  lightHandle.classList.toggle("selected-light-handle",
    relightSelectedLight === "key");
  renderLightHandles(); // per-light handles for the rest of the rig
}
function setLightFromPointer(e, lightName) {
  const host = $("ws-preview");
  const stage = ((host && host.contains(lightHandle))
    ? host : $("rel-stage")).getBoundingClientRect();
  if (!stage.width || !stage.height) return;
  // Invert the preview zoom (bundle 12): the pointer is in stage
  // pixels, azimuth/elevation live in frame fractions.
  const z = typeof relPreviewZoom !== "undefined"
    ? relPreviewZoom : { scale: 1, panX: 0, panY: 0 };
  const rawX = (e.clientX - stage.left) / stage.width;
  const rawY = (e.clientY - stage.top) / stage.height;
  const fx = Math.min(1, Math.max(0,
    0.5 + (rawX - z.panX / stage.width - 0.5) / z.scale));
  const fy = Math.min(1, Math.max(0,
    0.5 + (rawY - z.panY / stage.height - 0.5) / z.scale));
  const az = Math.round(fx * 360), el = Math.round(90 - fy * 150);
  if (lightName && lightName !== "key") {
    const light = ensureRelightLights()
      .find((l) => l.name === lightName);
    if (!light) return;
    relightSelectedLight = lightName;
    light.azimuth = az; light.elevation = el;
    syncLightHandle(); syncLightEditor(); renderLightList();
    clearTimeout(liveTimer);
    liveTimer = setTimeout(liveRelight, 20);
    return;
  }
  relightSelectedLight = "key";
  $("rel-az").value = az;
  $("rel-el").value = el;
  syncLightHandle();
  // Both sliders changed: dispatching only azimuth left the
  // elevation readout (and any elevation listener) showing the
  // pre-drag value while the render used the new one.
  $("rel-az").dispatchEvent(new Event("input")); // debounced live relight
  $("rel-el").dispatchEvent(new Event("input"));
}
lightHandle.addEventListener("pointerdown", (e) => {
  e.preventDefault();
  selectLight("key", true);
  lightHandle.setPointerCapture(e.pointerId);
  relLightDragging = true;
  lightHandle.classList.add("dragging");
  setLightFromPointer(e);
});
lightHandle.addEventListener("pointermove", (e) => {
  if (lightHandle.classList.contains("dragging")) setLightFromPointer(e);
});
["pointerup", "pointercancel"].forEach((ev) =>
  lightHandle.addEventListener(ev, () => {
    relLightDragging = false;
    lightHandle.classList.remove("dragging");
    liveRelight(); // full preview resolution on release
  }));
lightHandle.addEventListener("keydown", (e) => {
  const step = e.shiftKey ? 15 : 5;
  let az = Number($("rel-az").value), el = Number($("rel-el").value);
  if (e.key === "ArrowLeft") az -= step;
  else if (e.key === "ArrowRight") az += step;
  else if (e.key === "ArrowUp") el += step;
  else if (e.key === "ArrowDown") el -= step;
  else return;
  e.preventDefault(); e.stopPropagation();
  relightSelectedLight = "key";
  $("rel-az").value = ((az % 360) + 360) % 360;
  $("rel-el").value = Math.min(90, Math.max(-60, el));
  syncLightHandle();
  $("rel-az").dispatchEvent(new Event("input"));
  $("rel-el").dispatchEvent(new Event("input")); // readout, as above
});
["rel-az", "rel-el"].forEach((id) =>
  $(id).addEventListener("input", () => {
    syncLightHandle();
    if (typeof drawLightGizmo === "function")
      drawLightGizmo();
  }));
syncLightHandle();


// Relight Studio layout (v0.253.0): fixed-height studio --
// Looks (240) | centre preview (flex) | tabbed Tools (340), each
// column scrolling internally, AE-style timeline along the
// bottom. Existing nodes move (ids/listeners preserved); the
// old bottom tool chain becomes tabs at the TOP of Tools:
// Lights/Colour/Effects/Matte/Lens/Post/Export.
const RELIGHT_STAGES = [
  ["lights", "Lights", ["rel-az", "rel-el", "rel-int", "rel-color",
    "rel-gobo", "rel-gobo-strength", "rel-gobo-angle",
    "rel-gobo-scale", "rel-gobo-softness", "rel-gobo-image",
    "rel-rays", "rel-rays-falloff", "rel-anim", "rel-anim-lights",
    "rel-end-az",
    "rel-end-el", "rel-end-int", "rel-end-color", "rel-easing",
    "rel-anim-loop", "rel-mid", "rel-mid-at", "rel-mid-az",
    "rel-mid-el", "rel-mid-int", "rel-mid-color",
    "rel-curve-box"]],
  ["colour", "Colour", ["rel-shadow-tint",
    "rel-shadow-tint-strength"]],
  ["effects", "Effects", []],
  ["matte", "Matte", ["rel-alpha-bypass", "rel-plate-btn",
    "rel-plate-premult", "rel-cel", "rel-spec", "rel-shadow"]],
  ["lens", "Lens", ["rel-glow"]],
  ["post", "Post", ["rel-style"]],
  ["export", "Export", ["rel-output-mode", "rel-imgfmt",
    "rel-container", "rel-codec", "rel-crf", "rel-also-exr",
    "rel-format-details", "rel-om-hint", "rel-custom-name",
    "rel-save-custom"]],
];
// Always reachable without hunting tabs: Live + Render live in
// the centre toolbar, Save preset in the Export tab.
const RELIGHT_ALWAYS = ["rel-live", "rel-render", "rel-save-custom",
  "rel-custom-name"];
// Extra-tool tab per key (unlisted post-chain keys land in Post).
const RELIGHT_EXTRA_STAGES = {
  fill_intensity: "lights", fill_color: "lights",
  rim_intensity: "lights", rim_color: "lights",
  back_intensity: "lights", back_color: "lights",
  key_distance: "lights", key_radius: "lights",
  key_wrap: "lights", ambient_intensity: "lights",
  ambient_color: "lights",
  saturation: "colour", vibrance: "colour",
  temperature: "colour", tint: "colour", highlights: "colour",
  shadows_lift: "colour", whites: "colour", blacks: "colour",
  gamma: "colour", lift: "colour", gain: "colour",
  hue_shift: "colour", split_shadow_strength: "colour",
  split_highlight_strength: "colour", duotone_strength: "colour",
  sepia: "colour", bleach_bypass: "colour",
  teal_orange: "colour", cross_process: "colour",
  exposure: "colour",
  fog_strength: "effects", fog_color: "effects",
  outline_strength: "effects", light_wrap: "effects",
  edge_glow: "effects", posterize_mix: "effects",
  cel_softness: "matte", normal_strength: "matte",
  diffuse_mix: "matte", roughness_scale: "matte",
  metallic_scale: "matte", ao_strength: "matte",
  rim_strength: "matte", rim_power: "matte",
  depth_strength: "matte", depth_black: "matte",
  depth_white: "matte", depth_gamma: "matte",
  lineart_preserve: "matte",
  glow_threshold: "lens", chromatic_aberration: "lens",
  halation: "lens", diffusion: "lens", blur_amount: "lens",
  depth_blur: "lens", focal_depth: "lens",
  vignette_strength: "lens", vignette_size: "lens",
  vignette_protect_subject: "lens", grain_amount: "lens",
  sharpen: "post", clarity: "post", dehaze: "post",
};
const RELIGHT_GROUPS = {
  lights: ["Light list", "Key light", "Fill / rim / back",
    "Gobo & rays", "Animation"],
  colour: ["Colour"],
  effects: ["Effects", "Overlay layers"],
  matte: ["Matte & passes", "Character plate"],
  lens: ["Lens"],
  post: ["Post"],
  export: ["Export", "Custom preset"],
};
const RELIGHT_BLEND_MODES = ["normal", "multiply", "screen",
  "overlay", "add", "subtract", "divide", "soft_light",
  "hard_light", "color_dodge", "color_burn", "linear_dodge",
  "darken", "lighten", "difference"];
// Controls that need a generated pass to do their job. Badge
// always; disable only when the loaded job is KNOWN to lack the
// pass (manifest/timeline truth, never a guess).
const RELIGHT_PASS_REQUIREMENTS = {
  "rel-shadow": "depth", "rel-rays": "depth",
  "rel-alpha-bypass": "alpha", "rel-plate-btn": "alpha",
  "rel-spec": "specular",
  "rel-x-depth_blur": "depth", "rel-x-focal_depth": "depth",
  "rel-x-depth_strength": "depth", "rel-x-depth_black": "depth",
  "rel-x-depth_white": "depth", "rel-x-depth_gamma": "depth",
  "rel-x-fog_strength": "depth", "rel-x-outline_strength": "depth",
  "rel-x-dehaze": "depth",
  "rel-x-normal_strength": "normal",
  "rel-x-diffuse_mix": "basecolor",
  "rel-x-roughness_scale": "roughness",
  "rel-x-metallic_scale": "metallic", "rel-x-ao_strength": "ao",
  "rel-x-light_wrap": "alpha", "rel-x-edge_glow": "alpha",
  "rel-x-vignette_protect_subject": "alpha",
};
let currentRelightStage = "lights";
let relLightEditorTab = "position";

function relightGroupFor(id, stage) {
  if (stage === "lights") {
    if (/^rel-(az|el|int|color)$/.test(id)) return "Key light";
    if (/^rel-(gobo|rays)/.test(id)) return "Gobo & rays";
    if (/^rel-(anim|end|mid|easing|curve)/.test(id))
      return "Animation";
    return "Fill / rim / back";
  }
  if (stage === "matte")
    return /plate|alpha-bypass/.test(id)
      ? "Character plate" : "Matte & passes";
  if (stage === "export")
    return /custom|save/.test(id) ? "Custom preset" : "Export";
  return (RELIGHT_GROUPS[stage] || ["Post"])[0];
}
function tagRelightStage(id, stage) {
  const el = $(id);
  if (!el) return;
  // Filter at the individual control/label level: tagging whole
  // .sliders blocks showed every slider in the block for any tab.
  const target = el.closest("label") || el;
  target.dataset.relStage = stage;
  target.dataset.relGroup = relightGroupFor(id, stage);
}
function groupBody(stage, group) {
  return document.querySelector(
    `.rel-tool-group[data-rel-stage-panel="${stage}"]` +
    `[data-rel-group="${group}"] .rel-group-body`);
}
function distributeRelightTools() {
  // Move every tagged control into its tab/group. Runs at layout
  // time (HTML controls) and again after the extra tools build.
  document.querySelectorAll(
    "#rel-tool-staging [data-rel-stage], " +
    "#rel-extra-tools [data-rel-stage]").forEach((el) => {
    const body = groupBody(el.dataset.relStage,
      el.dataset.relGroup ||
      relightGroupFor("", el.dataset.relStage));
    if (body) body.appendChild(el);
  });
}
function selectRelightStage(stage) {
  if (!RELIGHT_STAGES.some(([id]) => id === stage)) stage = "lights";
  currentRelightStage = stage;
  document.querySelectorAll("#rel-tool-tabs [role='tab']")
    .forEach((b) => {
      const on = b.dataset.stage === stage;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
    });
  document.querySelectorAll("#rel-tools-grid .rel-tool-cell")
    .forEach((b) => b.setAttribute("aria-pressed",
      String(b.dataset.toolStage === stage)));
  applyToolSearch();
}
let relToolSearchActive = false;
function applyToolSearch() {
  const input = $("rel-tool-search");
  const query = input ? input.value.trim().toLowerCase() : "";
  if (query) relToolSearchActive = true;
  document.querySelectorAll(".rel-tabpanel").forEach((panel) => {
    const stage = panel.dataset.stage;
    if (!query) {
      panel.hidden = stage !== currentRelightStage;
      panel.querySelectorAll(".rel-tool-group").forEach((g, i) => {
        g.hidden = false;
        // Clearing a search restores the saved workspace
        // layout (bundle 13; first group per tab by default)
        // instead of leaving every group the search touched
        // expanded -- or clobbering the user's collapse choices.
        if (relToolSearchActive)
          g.open = typeof panelOpenSaved === "function"
            ? panelOpenSaved(g, i === 0) : i === 0;
        g.querySelectorAll("[data-rel-stage]").forEach((el) => {
          el.hidden = false;
        });
      });
      return;
    }
    // Search looks across every tab: matching controls surface
    // wherever they live, groups without a match collapse away.
    let panelHit = false;
    panel.querySelectorAll(".rel-tool-group").forEach((g) => {
      let hit = false;
      g.querySelectorAll("[data-rel-stage]").forEach((el) => {
        const text = (el.textContent + " " +
          (el.querySelector("input,select,button") || el).id)
          .toLowerCase();
        el.hidden = !text.includes(query);
        if (!el.hidden) hit = true;
      });
      const custom = g.querySelector(
        "#rel-light-list-wrap, #rel-overlay-wrap");
      if (custom && custom.textContent.toLowerCase()
          .includes(query)) hit = true;
      g.hidden = !hit;
      if (hit) { g.open = true; panelHit = true; }
    });
    panel.hidden = !panelHit;
  });
  if (!query) relToolSearchActive = false;
}
function controlIsDirty(el) {
  if (el.id && el.id.startsWith("rel-x-"))
    return relightExtraDirty.has(el.id.slice("rel-x-".length));
  if (el.type === "checkbox") return el.checked !== el.defaultChecked;
  if (el.tagName === "SELECT")
    return [...el.options].some((o) => o.defaultSelected) &&
      !el.options[el.selectedIndex]?.defaultSelected;
  return el.defaultValue !== undefined &&
    String(el.value) !== String(el.defaultValue);
}
function refreshDirtyBadges() {
  document.querySelectorAll(".rel-tool-group").forEach((g) => {
    const badge = g.querySelector(".dirty-badge");
    if (!badge) return;
    let count = [...g.querySelectorAll("input, select")]
      .filter(controlIsDirty).length;
    if (g.dataset.relGroup === "Light list")
      count += Math.max(0, ensureRelightLights().length - 4);
    if (g.dataset.relGroup === "Overlay layers")
      count += relightOverlays.length;
    badge.hidden = !count;
    badge.textContent = count ? String(count) : "";
    badge.title = count
      ? `${count} changed control(s) in this group` : "";
  });
}
function applyPassBadges() {
  for (const [id, pass] of
       Object.entries(RELIGHT_PASS_REQUIREMENTS)) {
    const el = $(id);
    if (!el) continue;
    const label = el.closest("label") || el.parentElement;
    if (!label) continue;
    let badge = label.querySelector(
      `.pass-badge[data-pass="${pass}"]`);
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "pass-badge pill";
      badge.dataset.pass = pass;
      label.appendChild(badge);
    }
    const known = Array.isArray(relightKnownPasses);
    const missing = known && !relightKnownPasses.includes(pass);
    badge.textContent = missing ? `no ${pass} pass` : pass;
    badge.classList.toggle("warn", !!missing);
    badge.title = missing
      ? `This job has no ${pass} pass — regenerate with it to ` +
        "use this control"
      : `Needs the ${pass} pass`;
    label.classList.toggle("pass-missing", !!missing);
    if (missing) {
      if (!el.disabled) el.dataset.passDisabled = "1";
      el.disabled = true;
    } else if (el.dataset.passDisabled) {
      el.disabled = false;
      delete el.dataset.passDisabled;
    }
  }
}

// ---- Shared MBL preset browser (Phase 2, v0.296.0) --------------
// One browser grammar for Relight presets and CC looks: category
// chips row + thumbnail/chip cards, click applies instantly.
// Callers keep their own data/apply semantics (relight preset vs
// CC look append/replace); the anatomy is shared, not duplicated.
function mblBrowserChips(host, cats, active, onPick, opts) {
  const o = opts || {};
  host.innerHTML = "";
  for (const cat of cats) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = (o.chipClass || "cc-chip") +
      (cat === active ? " on" : "");
    chip.textContent = cat;
    if (o.dataAttr) chip.dataset[o.dataAttr] = cat;
    chip.dataset.focusKey = (o.focusPrefix || "cat:") + cat;
    chip.setAttribute("aria-pressed", String(cat === active));
    chip.addEventListener("click", () => onPick(cat));
    host.appendChild(chip);
  }
}
function mblBrowserCard(opts) {
  const main = document.createElement("button");
  main.type = "button";
  main.className = opts.mainClass || "cc-look-main";
  if (opts.active) main.classList.add("active-preset");
  if (opts.focusKey) main.dataset.focusKey = opts.focusKey;
  if (opts.dataset)
    for (const [k, v] of Object.entries(opts.dataset))
      main.dataset[k] = v;
  if (opts.ariaLabel)
    main.setAttribute("aria-label", opts.ariaLabel);
  if (opts.titleAttr) main.title = opts.titleAttr;
  let head = "";
  if (opts.thumb)
    head = `<img alt="" loading="lazy" decoding="async" ` +
      `src="${esc(opts.thumb)}">`;
  else if (opts.noThumbText)
    head = `<span class="cc-look-noimg">` +
      `${esc(opts.noThumbText)}</span>`;
  else if (opts.chipsHtml) head = opts.chipsHtml;
  main.innerHTML = head +
    `<span class="${opts.nameClass || "cc-look-name"}">` +
    `${esc(opts.title)}</span>` +
    `<span class="${opts.subClass || "cc-look-sub"}">` +
    `${esc(opts.sub)}</span>` +
    (opts.desc
      ? `<span class="look-desc">${esc(opts.desc)}</span>` : "");
  main.addEventListener("click", opts.onClick);
  if (!opts.onAppend) return main;
  const el = document.createElement("div");
  el.className = opts.wrapperClass || "cc-look-card";
  el.setAttribute("role", "listitem");
  el.appendChild(main);
  const plus = document.createElement("button");
  plus.type = "button";
  plus.className = "cc-look-append";
  plus.textContent = "+ Append";
  if (opts.appendFocusKey)
    plus.dataset.focusKey = opts.appendFocusKey;
  plus.setAttribute("aria-label",
    `Append ${opts.title} to the current chain`);
  plus.title = "Append to the current chain instead of " +
    "replacing it";
  plus.addEventListener("click", opts.onAppend);
  el.appendChild(plus);
  return el;
}

// ---- Looks column -------------------------------------------------
// Preset cards carry the engine's category + description
// (/api/status, bundle 10); category chips + search filter both
// the colour-chip cards and the rendered-on-your-clip thumbs.
let relLookCategory = "All";
let relLookSearch = "";
function setLooksStatus(text) {
  const el = $("rel-looks-status");
  if (el) el.textContent = text;
}
function lookPresetEntries() {
  const entries = (state.presets || []).map((p) => ({
    id: p.id, label: p.label || p.id, custom: false,
    category: p.category || "Built-in",
    description: p.description || "",
    settings: p.settings || {} }));
  for (const name of state.custom_presets || [])
    entries.push({ id: name, label: name, custom: true,
      category: "Custom",
      description: "Your saved preset.",
      settings: (state.custom_preset_settings || {})[name] || {} });
  return entries;
}
function lookEntryMatches(entry) {
  if (relLookCategory !== "All" &&
      entry.category !== relLookCategory) return false;
  const q = relLookSearch.trim().toLowerCase();
  if (!q) return true;
  return (entry.label + " " + entry.category + " " +
    entry.description).toLowerCase().includes(q);
}
function renderLookCategoryChips() {
  const host = $("rel-look-cats");
  if (!host) return;
  const cats = ["All", ...new Set(lookPresetEntries()
    .map((e) => e.category))];
  if (!cats.includes(relLookCategory)) relLookCategory = "All";
  const focusKey = captureFocusKey(host);
  mblBrowserChips(host, cats, relLookCategory, (cat) => {
    relLookCategory = cat;
    renderLookCategoryChips();
    applyLookFilter();
  }, { chipClass: "look-cat-chip", dataAttr: "lookCategory",
       focusPrefix: "look-cat:" });
  restoreFocusKey(host, focusKey);
}
function applyLookFilter() {
  const host = $("rel-previews");
  if (!host) return;
  const entries = new Map(lookPresetEntries()
    .map((e) => [e.id, e]));
  let shown = 0, total = 0;
  host.querySelectorAll("button[data-preset-id]")
    .forEach((btn) => {
      total++;
      const entry = entries.get(btn.dataset.presetId);
      // A thumb for a preset the status no longer lists stays
      // visible only under All with no search (never silently
      // filtered away by a category it does not have).
      const show = entry ? lookEntryMatches(entry)
        : relLookCategory === "All" && !relLookSearch.trim();
      btn.hidden = !show;
      if (show) shown++;
      btn.classList.toggle("active-preset",
        btn.dataset.presetId === relightActivePresetId);
    });
  let empty = $("rel-looks-filter-empty");
  if (total && !shown) {
    if (!empty) {
      empty = document.createElement("div");
      empty.className = "looks-empty";
      empty.id = "rel-looks-filter-empty";
      host.appendChild(empty);
    }
    empty.hidden = false;
    empty.textContent = "No looks match" +
      (relLookSearch.trim()
        ? ` “${relLookSearch.trim()}”` : "") +
      (relLookCategory !== "All"
        ? ` in ${relLookCategory}` : "") +
      " — clear the search or pick All.";
  } else if (empty) empty.hidden = true;
  if (total)
    setLooksStatus(`${shown} of ${total} look` +
      `${total === 1 ? "" : "s"}` +
      (relLookCategory !== "All" ||
       relLookSearch.trim() ? " match the filter" : "") +
      " — click one to apply it live.");
}
function lookColourChips(settings) {
  const lights = {};
  if (Array.isArray(settings.lights))
    for (const l of settings.lights)
      if (l && l.name) lights[l.name] = l;
  for (const name of ["key", "fill", "rim", "back"])
    if (settings[name]) lights[name] =
      { ...(lights[name] || {}), ...settings[name] };
  const chips = ["key", "fill", "rim", "back"]
    .map((n) => lights[n] && lights[n].color)
    .filter((c) => typeof c === "string" && /^#[0-9a-f]{6}$/i
      .test(c));
  if (typeof settings.shadow_tint === "string" &&
      /^#[0-9a-f]{6}$/i.test(settings.shadow_tint))
    chips.push(settings.shadow_tint);
  return chips.length ? chips.slice(0, 5)
    : ["#ffd9a0", "#a8c8ff", "#ffffff"];
}
function renderLookCards(force) {
  const host = $("rel-previews");
  if (!host) return;
  renderLookCategoryChips();
  if (!force && host.querySelector("img")) {
    // Rendered preview thumbs stay; filter + active ring follow.
    applyLookFilter();
    return;
  }
  const entries = lookPresetEntries();
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  if (!entries.length) {
    const empty = document.createElement("div");
    empty.className = "looks-empty";
    empty.id = "rel-looks-empty";
    empty.textContent = "No looks yet — presets load with the " +
      "engine status; dial in a look and Save preset (Export tab).";
    host.appendChild(empty);
    setLooksStatus("Waiting for preset list…");
    return;
  }
  for (const entry of entries) {
    host.appendChild(mblBrowserCard({
      mainClass: "look-card", title: entry.label,
      sub: entry.category + (entry.custom ? "" : " · Built-in"),
      nameClass: "look-name", subClass: "look-kind",
      desc: entry.description || "",
      active: entry.id === relightActivePresetId,
      focusKey: "look:" + entry.id,
      dataset: { presetId: entry.id },
      chipsHtml: `<span class="look-chips">` +
        lookColourChips(entry.settings).map((c) =>
          `<span class="look-chip" ` +
          `style="background:${esc(c)}"></span>`).join("") +
        "</span>",
      titleAttr: `Apply “${entry.label}” to the sliders + ` +
        "live preview (Render exports it)",
      onClick: () => applyLookPreset(entry.id) }));
  }
  applyLookFilter();
  restoreFocusKey(host, focusKey);
  if (!$("rel-job") || !$("rel-job").value.trim())
    setLooksStatus("Pick a job folder, then click a look — it " +
      "applies live. Previews render on your clip.");
}
function applyLookPreset(presetId) {
  // Card click = sliders + live preview, never a full render.
  if (!applyPresetToSliders(presetId)) {
    setLooksStatus(`Look “${presetId}” has no settings to apply.`);
    return;
  }
  setLooksStatus(`Applied “${presetId}” — live preview updated; ` +
    "Render (centre toolbar) exports it.");
  $("rel-status").textContent =
    `Look “${presetId}” applied to sliders + live preview.`;
  liveRelight();
}

// ---- Light rig ----------------------------------------------------
const CANONICAL_LIGHTS = ["key", "fill", "rim", "back"];
function defaultRelightLights() {
  const num = (id, fallback) => {
    const el = $(id);
    const v = el ? Number(el.value) : NaN;
    return Number.isFinite(v) ? v : fallback;
  };
  return [
    { name: "key", enabled: true, azimuth: num("rel-az", 315),
      elevation: num("rel-el", 35), distance: 2.2, radius: 2.5,
      color: ($("rel-color") || {}).value || "#ffd9a0",
      intensity: num("rel-int", 1.4), wrap: 0.35, kind: "point",
      x: 0, y: 0, cone_angle: 45, cone_softness: 0.4, link: "both" },
    { name: "fill", enabled: true, azimuth: 45, elevation: 20,
      distance: 2.4, radius: 3.0, color: "#a8c8ff",
      intensity: 0.55, wrap: 0.6, kind: "point", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4, link: "both" },
    { name: "rim", enabled: true, azimuth: 180, elevation: 35,
      distance: 2.0, radius: 2.2, color: "#ffffff",
      intensity: 1.1, wrap: 0.15, kind: "rim", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4, link: "both" },
    { name: "back", enabled: false, azimuth: 180, elevation: 10,
      distance: 2.6, radius: 3.0, color: "#ff88cc",
      intensity: 0.8, wrap: 0.5, kind: "point", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4, link: "both" },
  ];
}
function normalizeLight(raw, fallback) {
  const base = { ...(fallback || defaultRelightLights()[0]) };
  const out = { ...base };
  if (!raw || typeof raw !== "object") return out;
  if (raw.name) out.name = String(raw.name);
  if (typeof raw.enabled === "boolean") out.enabled = raw.enabled;
  for (const key of ["azimuth", "elevation", "distance", "radius",
                     "intensity", "wrap", "x", "y", "cone_angle",
                     "cone_softness"]) {
    const v = Number(raw[key]);
    if (raw[key] !== undefined && Number.isFinite(v)) out[key] = v;
  }
  if (typeof raw.color === "string" &&
      /^#[0-9a-f]{6}$/i.test(raw.color)) out.color = raw.color;
  if (["point", "spot", "rim"].includes(raw.kind))
    out.kind = raw.kind;
  if (["both", "subject", "background"].includes(raw.link))
    out.link = raw.link;
  else if (!out.link) out.link = "both";
  return out;
}
function ensureRelightLights() {
  if (!Array.isArray(relightLights) || !relightLights.length)
    relightLights = defaultRelightLights();
  return relightLights;
}
function selectedLight() {
  const lights = ensureRelightLights();
  return lights.find((l) => l.name === relightSelectedLight) ||
    lights[0];
}
function seedRelightLightsFromSettings(st, named) {
  const defaults = defaultRelightLights();
  const byName = new Map();
  if (Array.isArray(st.lights))
    for (const raw of st.lights)
      if (raw && raw.name) byName.set(String(raw.name), raw);
  for (const [name, raw] of Object.entries(named || {}))
    byName.set(name, { ...(byName.get(name) || {}), ...raw,
                       name });
  const lights = [];
  for (const [name, raw] of byName)
    lights.push(normalizeLight(raw,
      defaults.find((d) => d.name === name)));
  for (const d of defaults)
    if (!byName.has(d.name)) lights.push({ ...d });
  // Canonical order first, user lights after (stable list).
  lights.sort((a, b) =>
    (CANONICAL_LIGHTS.indexOf(a.name) < 0 ? 99
      : CANONICAL_LIGHTS.indexOf(a.name)) -
    (CANONICAL_LIGHTS.indexOf(b.name) < 0 ? 99
      : CANONICAL_LIGHTS.indexOf(b.name)));
  relightLights = lights;
  if (!lights.some((l) => l.name === relightSelectedLight))
    relightSelectedLight = "key";
}
function relightSettingsLights(settings) {
  // Full rig for the engine. Key follows its sliders; fill/rim/
  // back follow dirty extra controls (settings[name] only exists
  // then) so untouched defaults never override a preset rig.
  return ensureRelightLights().map((light) => {
    const out = { ...light };
    if (light.name === "key" && settings.key)
      Object.assign(out, settings.key, { name: "key" });
    if (["fill", "rim", "back"].includes(light.name)) {
      if (settings[light.name])
        Object.assign(out, settings[light.name],
          { name: light.name });
      out.enabled = light.name === "fill" ? relightFillEnabled
        : light.name === "rim" ? relightRimEnabled
        : relightBackEnabled;
    }
    return out;
  });
}
function syncCanonicalEnabled(light) {
  if (light.name === "fill") relightFillEnabled = light.enabled;
  if (light.name === "rim") relightRimEnabled = light.enabled;
  if (light.name === "back") relightBackEnabled = light.enabled;
}
function syncCanonicalLightFromExtra(key, el) {
  const nested = /^(fill|rim|back)_(intensity|color)$/.exec(key);
  const lights = ensureRelightLights();
  if (nested) {
    const light = lights.find((l) => l.name === nested[1]);
    if (!light) return;
    light[nested[2]] = nested[2] === "color"
      ? el.value : Number(el.value);
    if (nested[2] === "intensity")
      light.enabled = Number(el.value) > 0;
    syncCanonicalEnabled(light);
  } else if (key.startsWith("key_")) {
    const light = lights.find((l) => l.name === "key");
    if (light) light[key.slice(4)] = Number(el.value);
  } else return;
  renderLightList(); syncLightEditor(); renderLightHandles();
}
function queueLiveRelight() {
  // Every lighting edit funnels here (lights, overlays, extra
  // tools) — note it for undo/history (bundle 22).
  if (typeof relNoteEdit === "function") relNoteEdit();
  clearTimeout(liveTimer);
  liveTimer = setTimeout(liveRelight, 20);
}
function renderLightList() {
  const host = $("rel-light-list");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  for (const light of ensureRelightLights()) {
    const row = document.createElement("div");
    row.className = "light-row" +
      (light.name === relightSelectedLight ? " selected" : "") +
      (light.enabled ? "" : " disabled-light");
    row.dataset.lightName = light.name;
    const eye = document.createElement("button");
    eye.type = "button"; eye.className = "eye-btn";
    eye.textContent = light.enabled ? "👁" : "—";
    eye.title = `${light.enabled ? "Disable" : "Enable"} ` +
      `${light.name} light`;
    eye.dataset.focusKey = "light-eye:" + light.name;
    eye.setAttribute("aria-pressed", String(light.enabled));
    eye.addEventListener("click", (e) => {
      e.stopPropagation();
      light.enabled = !light.enabled;
      syncCanonicalEnabled(light);
      renderLightList(); renderLightHandles(); queueLiveRelight();
    });
    const chip = document.createElement("span");
    chip.className = "look-chip";
    chip.style.background = light.color;
    const label = document.createElement("button");
    label.type = "button"; label.className = "light-row-main";
    label.textContent = `${light.name} · ${light.kind} · ` +
      `${Number(light.intensity).toFixed(2)}`;
    label.dataset.focusKey = "light:" + light.name;
    label.addEventListener("click", () =>
      selectLight(light.name, false));
    const solo = document.createElement("button");
    solo.type = "button"; solo.className = "solo-btn";
    solo.textContent = "Solo";
    solo.title = `Solo preview: only the ${light.name} light ` +
      "contributes (render keeps the full rig)";
    solo.dataset.focusKey = "light-solo:" + light.name;
    solo.setAttribute("aria-pressed",
      String(relightSoloLight === light.name));
    solo.addEventListener("click", (e) => {
      e.stopPropagation();
      setRelightSolo(light.name);
    });
    row.classList.toggle("soloed",
      relightSoloLight === light.name);
    row.append(eye, chip, label, solo);
    host.appendChild(row);
  }
  syncLightEditor();
  if (typeof syncRelAnimControls === "function" &&
      $("rel-anim-light"))
    syncRelAnimControls();
  restoreFocusKey(host, focusKey);
  renderRigChain();
}
// Rig chain (Phase 2): lights as MBL chain cards along the
// bottom -- icon/name/bypass/amount, click swaps the inspector,
// + inserts a light. Drag reorder is honestly disabled: lights
// sum in the engine, so card order cannot change the render.
const RIG_REORDER_NOTE = "Light order does not change the " +
  "render (lights sum), so chain reorder is disabled.";
function rigLightIcon(kind) {
  const paths = {
    point: '<circle cx="12" cy="12" r="4"/>' +
      '<path d="M12 2v3M12 19v3M2 12h3M19 12h3' +
      'M4.5 4.5l2 2M17.5 17.5l2 2M19.5 4.5l-2 2' +
      'M6.5 17.5l-2 2"/>',
    spot: '<path d="M9 3h6l-1 6h-4z"/>' +
      '<path d="M8 21l2.5-9M16 21l-2.5-9M12 21v-9"/>',
    rim: '<path d="M20 13A8.5 8.5 0 1 1 11 4a7 7 0 0 0 9 9z"/>' };
  return '<svg class="rig-icon" viewBox="0 0 24 24" ' +
    'fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'aria-hidden="true">' + (paths[kind] || paths.point) +
    "</svg>";
}
function renderRigChain() {
  const host = $("rel-rig-chain");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  const head = document.createElement("div");
  head.className = "rig-chain-head";
  head.innerHTML = "<b>Rig chain</b>" +
    `<span class="hint">${esc(RIG_REORDER_NOTE)} ` +
    "Click a card to edit it in the inspector.</span>";
  host.appendChild(head);
  const strip = document.createElement("div");
  strip.className = "rig-chain-strip";
  strip.setAttribute("role", "list");
  strip.setAttribute("aria-label", "Light rig chain");
  for (const light of ensureRelightLights()) {
    const card = document.createElement("div");
    card.className = "rig-card" +
      (light.name === relightSelectedLight ? " selected" : "") +
      (light.enabled ? "" : " bypassed");
    card.dataset.lightName = light.name;
    card.draggable = false;
    card.title = RIG_REORDER_NOTE;
    card.setAttribute("role", "listitem");
    card.setAttribute("aria-label",
      `${light.name} light, ${light.kind}, ` +
      `${light.enabled ? "on" : "bypassed"}` +
      (light.name === relightSelectedLight
        ? ", selected" : ""));
    const top = document.createElement("div");
    top.className = "rig-card-top";
    const nameBtn = document.createElement("button");
    nameBtn.type = "button";
    nameBtn.className = "rig-card-name";
    nameBtn.dataset.focusKey = "rig:" + light.name;
    nameBtn.innerHTML = rigLightIcon(light.kind) +
      `<span>${esc(light.name)}</span>` +
      `<span class="look-chip" style="background:` +
      `${esc(light.color)}"></span>`;
    nameBtn.setAttribute("aria-label",
      `Edit ${light.name} light in the inspector`);
    if (light.name === relightSelectedLight)
      nameBtn.setAttribute("aria-current", "true");
    nameBtn.addEventListener("click", () =>
      selectLight(light.name, true));
    const eye = document.createElement("button");
    eye.type = "button";
    eye.className = "eye-btn rig-bypass";
    eye.textContent = light.enabled ? "👁" : "—";
    eye.dataset.focusKey = "rig-eye:" + light.name;
    eye.title = `${light.enabled ? "Bypass" : "Enable"} ` +
      `${light.name} light`;
    eye.setAttribute("aria-pressed", String(light.enabled));
    eye.setAttribute("aria-label", eye.title);
    eye.addEventListener("click", (e) => {
      e.stopPropagation();
      light.enabled = !light.enabled;
      syncCanonicalEnabled(light);
      renderLightList(); renderLightHandles();
      queueLiveRelight();
    });
    top.append(nameBtn, eye);
    const meta = document.createElement("div");
    meta.className = "rig-card-meta";
    meta.textContent = `${light.kind} · az ` +
      `${Math.round(light.azimuth)}° · el ` +
      `${Math.round(light.elevation)}°`;
    const amount = document.createElement("label");
    amount.className = "rig-amount";
    const out = document.createElement("output");
    out.className = "slider-value";
    out.textContent = Number(light.intensity).toFixed(2);
    const range = document.createElement("input");
    range.type = "range";
    range.min = "0"; range.max = "3"; range.step = "0.05";
    range.value = light.intensity;
    range.dataset.focusKey = "rig-amount:" + light.name;
    range.setAttribute("aria-label",
      `Amount (intensity) of ${light.name} light`);
    range.addEventListener("input", () => {
      light.intensity = Number(range.value);
      out.textContent = Number(light.intensity).toFixed(2);
      if (light.name === "key") {
        $("rel-int").value = light.intensity;
        syncSliderValue("rel-int");
      }
      syncLightEditor();
      queueLiveRelight();
    });
    range.addEventListener("change", () => renderLightList());
    amount.append("Amount ", range, out);
    card.append(top, meta, amount);
    strip.appendChild(card);
  }
  const add = document.createElement("button");
  add.type = "button";
  add.className = "rig-add";
  add.id = "rel-rig-add";
  add.textContent = "+ Add light";
  add.title = "Insert a light into the rig chain";
  add.addEventListener("click", () => addLight());
  strip.appendChild(add);
  host.appendChild(strip);
  restoreFocusKey(host, focusKey);
}
function uniqueLightName(base) {
  const names = new Set(ensureRelightLights().map((l) => l.name));
  let name = base, suffix = 2;
  while (names.has(name)) name = `${base}-${suffix++}`;
  return name;
}
function addLight(copyOf) {
  const lights = ensureRelightLights();
  const light = copyOf
    ? { ...copyOf, name: uniqueLightName(copyOf.name + "-copy") }
    : normalizeLight({ name: uniqueLightName("light"),
        azimuth: 0, elevation: 45, intensity: 1,
        color: "#ffffff", enabled: true, kind: "point" });
  lights.push(light);
  relightSelectedLight = light.name;
  renderLightList(); renderLightHandles(); refreshDirtyBadges();
  queueLiveRelight();
}
function deleteSelectedLight() {
  const light = selectedLight();
  if (CANONICAL_LIGHTS.includes(light.name)) {
    // Canonical delete = disable: the engine always carries the
    // four rig lights, so removing one would silently resurrect.
    light.enabled = false;
    syncCanonicalEnabled(light);
    $("rel-status").textContent = `“${light.name}” is a rig ` +
      "light — disabled instead of deleted (eye re-enables it).";
  } else {
    const lights = ensureRelightLights();
    const idx = lights.indexOf(light);
    relightLights = lights.filter((l) => l.name !== light.name);
    // Select the neighbour, not "key": jumping to the rig meant
    // the next Delete press disabled the key light instead of
    // deleting the user light still on screen.
    const next = relightLights[Math.min(idx,
      relightLights.length - 1)];
    relightSelectedLight = next ? next.name : "key";
  }
  renderLightList(); renderLightHandles(); refreshDirtyBadges();
  queueLiveRelight();
}
function alignSelectedLight(action) {
  const light = selectedLight();
  const lights = ensureRelightLights();
  if (action === "left") light.azimuth = 270;
  else if (action === "centre") light.azimuth = 0;
  else if (action === "right") light.azimuth = 90;
  else if (action === "top") light.elevation = 75;
  else if (action === "middle") light.elevation = 35;
  else if (action === "bottom") light.elevation = -30;
  else if (action === "mirror")
    light.azimuth = (360 - light.azimuth) % 360;
  else if (action === "snap45") {
    light.azimuth = Math.round(light.azimuth / 45) * 45 % 360;
    light.elevation = Math.max(-60, Math.min(90,
      Math.round(light.elevation / 45) * 45));
  } else if (action === "distribute") {
    lights.forEach((l, i) => {
      l.azimuth = Math.round(i * 360 / lights.length);
    });
  }
  if (light.name === "key" || action === "distribute") {
    const key = lights.find((l) => l.name === "key");
    if (key) {
      $("rel-az").value = key.azimuth;
      $("rel-el").value = key.elevation;
      syncSliderValue("rel-az"); syncSliderValue("rel-el");
    }
  }
  renderLightList(); syncLightHandle(); queueLiveRelight();
}
function syncLightEditor() {
  const host = $("rel-light-editor");
  if (!host) return;
  const light = selectedLight();
  const set = (id, v) => {
    const el = $(id);
    if (el && document.activeElement !== el) el.value = v;
  };
  set("rel-le-az", light.azimuth); set("rel-le-el", light.elevation);
  set("rel-le-intensity", light.intensity);
  set("rel-le-color", light.color);
  set("rel-le-distance", light.distance);
  set("rel-le-radius", light.radius);
  set("rel-le-wrap", light.wrap);
  set("rel-le-cone", light.cone_angle);
  set("rel-le-cone-softness", light.cone_softness);
  set("rel-le-kind", light.kind);
  set("rel-le-link", light.link || "both");
  const title = $("rel-le-title");
  if (title) title.textContent =
    `${light.name} light (${light.kind})` +
    (light.enabled ? "" : " — disabled");
  // Numeric readouts follow the selected light from every
  // source (handle drag, list, align, preset, extra tools),
  // including while its own slider is the focused element.
  const out = (id, text) => {
    const el = $(id);
    if (el) el.textContent = text;
  };
  out("rel-le-az-value", Math.round(light.azimuth) + "°");
  out("rel-le-el-value", Math.round(light.elevation) + "°");
  out("rel-le-distance-value",
    Number(light.distance).toFixed(2));
  out("rel-le-intensity-value",
    Number(light.intensity).toFixed(2));
  out("rel-le-radius-value", Number(light.radius).toFixed(2));
  out("rel-le-wrap-value", Number(light.wrap).toFixed(2));
  out("rel-le-cone-value", Math.round(light.cone_angle) + "°");
  out("rel-le-cone-softness-value",
    Number(light.cone_softness).toFixed(2));
  // Cone shapes a spot's falloff AND the volumetric cone
  // volume for any kind (bundle 18), so it is never a no-op.
  const isSpot = light.kind === "spot";
  const coneHint = $("rel-le-cone-hint");
  if (coneHint) coneHint.textContent = isSpot
    ? "Cone half-angle + softness shape this spot's falloff " +
      "and its volumetric cone."
    : `Cone shapes ${light.name}'s volumetric cone volume ` +
      `(Volumetric cone slider); spot falloff needs Kind = Spot. ` +
      `Linking splits on the alpha matte — without an alpha ` +
      `pass the light links to both and the render says so.`;
  const chip = $("rel-selected-light");
  if (chip) {
    chip.textContent = `☀ ${light.name} · ${light.kind} · ` +
      `${Math.round(light.azimuth)}°/${Math.round(light.elevation)}°` +
      ` · ${Number(light.intensity).toFixed(2)}` +
      (light.enabled ? "" : " · off");
    chip.title = `Selected light: ${light.name} ` +
      `(${light.kind}${light.enabled ? "" : ", disabled"}) — ` +
      "open its inspector in the Lights tab";
    chip.style.setProperty("--light-chip-color", light.color);
  }
  host.querySelectorAll("[data-light-tab]").forEach((b) => {
    const on = b.dataset.lightTab === relLightEditorTab;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", String(on));
  });
  host.querySelectorAll("[data-light-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.lightPanel !== relLightEditorTab;
  });
  if (typeof drawLightGizmo === "function") drawLightGizmo();
}
function lightEditorChanged(field, value) {
  const light = selectedLight();
  light[field] = value;
  if (light.name === "key") {
    const map = { azimuth: "rel-az", elevation: "rel-el",
      intensity: "rel-int", color: "rel-color" };
    if (map[field]) {
      $(map[field]).value = value;
      if (map[field] !== "rel-color")
        syncSliderValue(map[field]);
    }
    if (["distance", "radius", "wrap"].includes(field)) {
      const el = $("rel-x-key_" + field);
      if (el) { el.value = value;
        relightExtraDirty.add("key_" + field); }
    }
    syncLightHandle();
  }
  if (["fill", "rim", "back"].includes(light.name) &&
      ["intensity", "color"].includes(field)) {
    const el = $(`rel-x-${light.name}_${field}`);
    if (el) { el.value = value;
      relightExtraDirty.add(`${light.name}_${field}`); }
    if (field === "intensity") {
      light.enabled = Number(value) > 0;
      syncCanonicalEnabled(light);
    }
  }
  renderLightList(); renderLightHandles(); refreshDirtyBadges();
  queueLiveRelight();
}
function renderLightHandles() {
  const stage = ($("ws-preview") &&
    $("ws-preview").contains(lightHandle))
    ? $("ws-preview") : $("rel-stage");
  if (!stage) return;
  const lights = ensureRelightLights()
    .filter((l) => l.name !== "key");
  const existing = [...stage.querySelectorAll(
    ".rel-light-handle-extra")];
  const signature = lights.map((l) => l.name).join(",");
  if (stage.dataset.lightHandles !== signature) {
    existing.forEach((el) => el.remove());
    stage.dataset.lightHandles = signature;
    for (const light of lights) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "light-handle rel-light-handle-extra";
      btn.dataset.lightName = light.name;
      btn.innerHTML = "<span aria-hidden=\"true\">☀</span>" +
        "<span class=\"light-handle-label\" " +
        "aria-hidden=\"true\"></span>";
      btn.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        selectLight(light.name, true);
        btn.setPointerCapture(e.pointerId);
        relLightDragging = true;
        btn.classList.add("dragging");
        setLightFromPointer(e, light.name);
      });
      btn.addEventListener("pointermove", (e) => {
        if (btn.classList.contains("dragging"))
          setLightFromPointer(e, light.name);
      });
      ["pointerup", "pointercancel"].forEach((ev) =>
        btn.addEventListener(ev, () => {
          relLightDragging = false;
          btn.classList.remove("dragging");
          liveRelight();
        }));
      btn.addEventListener("keydown", (e) => {
        // Fresh lookup: a preset re-seeds the rig with new
        // light objects under the same names, and this button
        // (kept by the name signature) closed over the stale
        // object — arrow keys moved a light no longer in the
        // rig while the inspector showed the real one unmoved.
        const light = ensureRelightLights()
          .find((l) => l.name === btn.dataset.lightName);
        if (!light) return;
        const step = e.shiftKey ? 15 : 5;
        if (e.key === "ArrowLeft") light.azimuth -= step;
        else if (e.key === "ArrowRight") light.azimuth += step;
        else if (e.key === "ArrowUp") light.elevation += step;
        else if (e.key === "ArrowDown") light.elevation -= step;
        else return;
        e.preventDefault(); e.stopPropagation();
        light.azimuth = ((light.azimuth % 360) + 360) % 360;
        light.elevation = Math.max(-60,
          Math.min(90, light.elevation));
        selectLight(light.name, true);
        queueLiveRelight();
      });
      stage.appendChild(btn);
    }
  }
  const placed = [];
  stage.querySelectorAll(".rel-light-handle-extra")
    .forEach((btn) => {
      const light = lights.find(
        (l) => l.name === btn.dataset.lightName);
      if (!light) return;
      const pos = lightHandlePos(light.azimuth,
        light.elevation, 17);
      btn.style.left = pos.left;
      btn.style.top = pos.top;
      const stagger = placed.filter((q) =>
        Math.abs(q.x - pos.x) < 9 &&
        Math.abs(q.y - pos.y) < 14).length;
      placed.push(pos);
      placeLightHandleLabel(btn, pos.x, pos.y,
        Math.min(3, stagger));
      const label = btn.querySelector(".light-handle-label");
      if (label) label.textContent = light.enabled
        ? light.name : light.name + " · off";
      btn.style.background =
        `radial-gradient(circle at 35% 35%, #ffffff, ` +
        `${light.color} 60%, ${light.color})`;
      btn.style.opacity = light.enabled ? "1" : "0.35";
      btn.classList.toggle("selected-light-handle",
        light.name === relightSelectedLight);
      btn.title = `${light.name} light` +
        `${light.enabled ? "" : " (disabled)"}: azimuth ` +
        `${Math.round(light.azimuth)}°, elevation ` +
        `${Math.round(light.elevation)}° — drag to move it`;
      btn.setAttribute("aria-label", btn.title);
    });
}

// ---- Overlay layers -----------------------------------------------
function defaultOverlay(source) {
  const count = relightOverlays.length + 1;
  const base = { id: `overlay-${count}`, source, path: "",
    color: "#ffffff", color2: "#000000", gradient: "linear",
    angle: 90, blend: "normal", opacity: 100, scale: 1,
    x: 0.5, y: 0.5, rotation: 0, enabled: true };
  if (source === "gradient")
    Object.assign(base, { color: "#ff2e63", color2: "#08d9d6",
      blend: "screen", opacity: 35 });
  if (source === "solid") base.opacity = 20;
  const ids = new Set(relightOverlays.map((o) => o.id));
  let i = count;
  while (ids.has(base.id)) base.id = `overlay-${++i}`;
  return base;
}
function selectedOverlay() {
  return relightOverlays.find(
    (o) => o.id === relightSelectedOverlay) ||
    relightOverlays[0] || null;
}
function overlayChanged() {
  renderOverlayList(); refreshDirtyBadges(); queueLiveRelight();
}
function renderOverlayList() {
  const host = $("rel-overlay-list");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  if (!relightOverlays.length) {
    host.innerHTML = "<p class=\"hint\">No overlay layers — " +
      "add a gradient, solid or image; they composite after " +
      "the post chain in live preview and renders.</p>";
  }
  for (const overlay of relightOverlays) {
    const row = document.createElement("div");
    row.className = "light-row" +
      (overlay.id === relightSelectedOverlay ? " selected" : "") +
      (overlay.enabled ? "" : " disabled-light");
    row.dataset.overlayId = overlay.id;
    const eye = document.createElement("button");
    eye.type = "button"; eye.className = "eye-btn";
    eye.textContent = overlay.enabled ? "👁" : "—";
    eye.title = `${overlay.enabled ? "Disable" : "Enable"} ` +
      `${overlay.id}`;
    eye.dataset.focusKey = "overlay-eye:" + overlay.id;
    eye.setAttribute("aria-pressed", String(overlay.enabled));
    eye.addEventListener("click", (e) => {
      e.stopPropagation();
      overlay.enabled = !overlay.enabled;
      overlayChanged();
    });
    const chip = document.createElement("span");
    chip.className = "look-chip";
    chip.style.background = overlay.source === "gradient"
      ? `linear-gradient(90deg, ${overlay.color}, ` +
        `${overlay.color2})` : overlay.color;
    const label = document.createElement("button");
    label.type = "button"; label.className = "light-row-main";
    label.textContent = `${overlay.id} · ${overlay.source} · ` +
      `${overlay.blend} · ${Math.round(overlay.opacity)}%`;
    label.dataset.focusKey = "overlay:" + overlay.id;
    label.addEventListener("click", () => {
      relightSelectedOverlay = overlay.id;
      renderOverlayList();
    });
    row.append(eye, chip, label);
    host.appendChild(row);
  }
  syncOverlayEditor();
  restoreFocusKey(host, focusKey);
}
function syncOverlayEditor() {
  const host = $("rel-overlay-editor");
  if (!host) return;
  const overlay = selectedOverlay();
  host.hidden = !overlay;
  if (!overlay) return;
  const set = (id, v) => {
    const el = $(id);
    if (el && document.activeElement !== el) el.value = v;
  };
  set("rel-ov-source", overlay.source);
  set("rel-ov-path", overlay.path || "");
  set("rel-ov-color", overlay.color);
  set("rel-ov-color2", overlay.color2);
  set("rel-ov-gradient", overlay.gradient);
  set("rel-ov-angle", overlay.angle);
  set("rel-ov-blend", overlay.blend);
  set("rel-ov-opacity", overlay.opacity);
  set("rel-ov-scale", overlay.scale);
  set("rel-ov-x", overlay.x); set("rel-ov-y", overlay.y);
  set("rel-ov-rotation", overlay.rotation);
  const title = $("rel-ov-title");
  if (title) title.textContent = `${overlay.id} (${overlay.source})`;
}

// ---- Timeline -----------------------------------------------------
function localTimelineFallback(job, frames, fps) {
  const count = Math.max(1, Math.floor(Number(frames) || 1));
  const layer = (id, name, kind, extra) => ({
    id, name, kind, media: null, pass: null, start_frame: 0,
    in_frame: 0, duration_frames: count, enabled: true,
    guide: false, blend: "normal", opacity: 100, effects: [],
    relight_settings: null, keyframes: [],
    transition_in: null, ...(extra || {}) });
  return {
    kind: "amvfx-timeline", schema: 1,
    name: (job || "timeline").split(/[\\/]/).filter(Boolean)
      .pop() || "timeline",
    job_dir: job || "", fps: Number(fps) || 24, frames: count,
    width: 0, height: 0, scene_cuts: [], markers: [],
    layers: [layer("source", "Source", "source",
               { media: "source", pass: "source" }),
             layer("relight", "Relight", "relight",
               { relight_settings: sliderSettings() })],
    lights: sliderSettings().lights, ambient: {},
    relight_settings: sliderSettings(), warnings: [], missing: [],
  };
}
function timelineLayer(id) {
  return relTimeline && (relTimeline.layers || [])
    .find((l) => l.id === id);
}
function syncTimelineFromStudio() {
  if (!relTimeline) return null;
  const settings = sliderSettings();
  relTimeline.relight_settings = settings;
  relTimeline.lights = settings.lights;
  const job = $("rel-job").value.trim();
  if (job) relTimeline.job_dir = job;
  // The topmost relight segment carries the current look; split
  // segments keep their own settings (scene-cut workflow).
  const relightLayers = (relTimeline.layers || [])
    .filter((l) => l.kind === "relight");
  if (relightLayers.length)
    relightLayers[relightLayers.length - 1].relight_settings =
      settings;
  return relTimeline;
}
async function onRelightJobLoaded(job, info) {
  // Timeline model from the engine (manifest-exclusive); local
  // source+relight fallback when the build route refuses.
  let tl = null;
  try {
    const r = await api("POST", "/api/timeline/build",
      { job_dir: job, settings: sliderSettings() });
    if (r && r.timeline) tl = r.timeline;
    else if (r && r.error) throw new Error(r.error);
  } catch (e) {
    tl = null;
    $("rel-timeline-status").textContent =
      "Timeline build unavailable (" + e.message +
      ") — showing local source + relight layers.";
  }
  if ($("rel-job").value.trim() !== job) return;
  relTimelineZoom = 1; // new job starts fitted
  relTimeline = tl || localTimelineFallback(job,
    (info && (info.count ||
      (info.frames && info.frames.length))) || 1,
    info && info.fps);
  if (!Array.isArray(relightKnownPasses) &&
      Array.isArray(relTimeline.layers)) {
    const present = relTimeline.layers
      .map((l) => l.pass).filter(Boolean);
    if (present.length) {
      relightKnownPasses = present;
      applyPassBadges();
    }
  }
  relTimelineSelected =
    (relTimeline.layers[relTimeline.layers.length - 1] || {}).id
    || "";
  renderTimeline();
  refreshTimelineLibrary();
  // Preset previews auto-run once per job load (not per scrub).
  if (relPreviewsAutoJob !== job && !relJobBusy) {
    relPreviewsAutoJob = job;
    loadPresetPreviews();
  }
}
let relTimelineWave = null, relTimelineWaveToken = 0;
async function loadTimelineWaveform(job) {
  const token = ++relTimelineWaveToken;
  const note = $("rel-timeline-audio-note");
  try {
    const r = await api("POST", "/api/audio/waveform",
      { job_dir: job, buckets: 720 });
    if (token !== relTimelineWaveToken) return;
    relTimelineWave = r && r.has_audio ? r : null;
    if (note) note.textContent = relTimelineWave
      ? "waveform = sync reference"
      : ((r && r.note) || "no audio");
  } catch (e) {
    if (token !== relTimelineWaveToken) return;
    relTimelineWave = null;
    if (note) note.textContent =
      "waveform unavailable: " + e.message;
  }
  drawTimelineWaveform();
}
function drawTimelineWaveform() {
  const canvas = $("rel-timeline-waveform");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const W = canvas.width, H = canvas.height, mid = H / 2;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "rgba(127,127,127,0.35)";
  ctx.fillRect(0, mid, W, 1);
  const wave = relTimelineWave;
  if (wave && wave.buckets) {
    ctx.fillStyle = "#7fc4ff";
    for (let i = 0; i < wave.buckets; i++) {
      const x = i / wave.buckets * W;
      const top = mid - (wave.max[i] || 0) * (mid - 2);
      const bottom = mid - (wave.min[i] || 0) * (mid - 2);
      ctx.fillRect(x, top, Math.max(1, W / wave.buckets - 0.5),
                   Math.max(1, bottom - top));
    }
  }
  if (relTimeline) {
    const total = Math.max(1, relTimeline.frames || 1);
    const frac = Math.min(1, Math.max(0,
      relPlayer.frame / total));
    ctx.fillStyle = "#ffb347";
    ctx.fillRect(Math.min(W - 2, frac * W), 0, 2, H);
  }
}
function seekRelPlayer(frame) {
  const target = Math.max(0, Math.floor(Number(frame) || 0));
  if (relPlayer.mode === "sequence")
    relPlayer.seekFrame(target);
  else if (relPlayer.mode === "video")
    relPlayer.video.currentTime = target / relPlayer.fps;
  syncTimelinePlayhead(target);
}
function syncTimelinePlayhead(frame, follow) {
  const head = $("rel-timeline-playhead");
  const readout = $("rel-timeline-frame");
  if (!relTimeline || !head) return;
  const current = frame === undefined ? relPlayer.frame : frame;
  const total = Math.max(1, relTimeline.frames || 1);
  const frac = Math.min(1, Math.max(0, current / total));
  head.style.left = `calc(180px + (100% - 180px) * ${frac})`;
  if (readout) readout.textContent =
    `frame ${current + 1}/${total} @ ${relTimeline.fps || 24} fps`;
  if (typeof syncTimelinePreview === "function")
    syncTimelinePreview(current, total);
  drawTimelineWaveform();
  // Zoomed in, playback used to run the playhead off-screen
  // with no follow; only follow player frames, never a layer
  // click/rebuild (that would yank the user's scroll).
  if (follow && relTimelineZoom > 1) {
    const scroll = document.querySelector(".tl-scroll");
    const inner = $("rel-timeline-zoom");
    if (scroll && inner && inner.clientWidth) {
      const headX = 180 + (inner.clientWidth - 180) * frac;
      if (headX < scroll.scrollLeft + 40 ||
          headX > scroll.scrollLeft + scroll.clientWidth - 40)
        scroll.scrollLeft = Math.max(0,
          headX - scroll.clientWidth / 2);
    }
  }
}
function applyTimelineZoom() {
  const inner = $("rel-timeline-zoom");
  if (inner) inner.style.width = (relTimelineZoom * 100) + "%";
  const slider = $("rel-tl-zoom");
  if (slider && document.activeElement !== slider)
    slider.value = relTimelineZoom;
  const readout = $("rel-tl-zoom-value");
  if (readout) readout.textContent =
    relTimelineZoom === 1 ? "Fit"
      : relTimelineZoom.toFixed(1).replace(/\.0$/, "") + "×";
  const fit = $("rel-tl-zoom-fit");
  if (fit) fit.disabled = relTimelineZoom === 1;
}
function setTimelineZoom(zoom) {
  const next = Math.min(12, Math.max(1, Number(zoom) || 1));
  const scroll = document.querySelector(".tl-scroll");
  // Keep the centre of the visible lanes centred across the
  // zoom instead of jumping back to frame 1.
  const centreFrac = scroll && scroll.scrollWidth
    ? (scroll.scrollLeft + scroll.clientWidth / 2) /
      scroll.scrollWidth : 0;
  relTimelineZoom = next;
  applyTimelineZoom();
  renderTimeline();
  if (scroll && scroll.scrollWidth)
    scroll.scrollLeft = Math.max(0,
      centreFrac * scroll.scrollWidth -
      scroll.clientWidth / 2);
}
function timelineRulerStep(total, zoom) {
  // Nice 1/2/5 steps, denser as you zoom in.
  const target = total / (12 * Math.max(1, zoom || 1));
  for (const step of [1, 2, 5, 10, 20, 50, 100, 200, 500,
                      1000, 2000, 5000, 10000])
    if (step >= target) return step;
  return 10000;
}
function timelineStatus(text) {
  const el = $("rel-timeline-status");
  if (el) el.textContent = text;
}
function uniqueLayerId(base) {
  const ids = new Set((relTimeline.layers || []).map((l) => l.id));
  let id = base, suffix = 2;
  while (ids.has(id)) id = `${base}-${suffix++}`;
  return id;
}
function splitTimelineLayer() {
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) { timelineStatus("Select a layer to split."); return; }
  const frame = relPlayer.frame;
  const start = layer.start_frame || 0;
  const end = start + (layer.duration_frames || 0);
  if (!(start < frame && frame < end)) {
    timelineStatus(`Split needs the playhead strictly inside ` +
      `“${layer.name}” (frames ${start + 1}–${end}); ` +
      `playhead is on frame ${frame + 1}.`);
    return;
  }
  const right = JSON.parse(JSON.stringify(layer));
  right.id = uniqueLayerId(layer.id + "-b");
  right.name = `${layer.name} (2)`;
  right.start_frame = frame;
  right.in_frame = (layer.in_frame || 0) + (frame - start);
  right.duration_frames = end - frame;
  right.transition_in = null; // continuation, not an entrance
  layer.duration_frames = frame - start;
  layer.keyframes = (layer.keyframes || [])
    .filter((kf) => (kf.frame || 0) < frame);
  right.keyframes = (right.keyframes || [])
    .filter((kf) => (kf.frame || 0) >= frame);
  relTimeline.layers.splice(
    relTimeline.layers.indexOf(layer) + 1, 0, right);
  relTimelineSelected = right.id;
  renderTimeline();
  timelineStatus(`Split “${layer.name}” at frame ${frame + 1}; ` +
    "the right segment keeps its own relight settings.");
}
function duplicateTimelineLayer() {
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) return;
  const copy = JSON.parse(JSON.stringify(layer));
  copy.id = uniqueLayerId(layer.id + "-copy");
  copy.name = `${layer.name} copy`;
  relTimeline.layers.splice(
    relTimeline.layers.indexOf(layer) + 1, 0, copy);
  relTimelineSelected = copy.id;
  renderTimeline();
}
function deleteTimelineLayer() {
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) return;
  const idx = relTimeline.layers.indexOf(layer);
  relTimeline.layers = relTimeline.layers
    .filter((l) => l.id !== layer.id);
  // Neighbour selection: repeated Delete walks the stack instead
  // of teleporting to the top layer each time.
  relTimelineSelected = (relTimeline.layers[
    Math.min(idx, relTimeline.layers.length - 1)] || {}).id || "";
  renderTimeline();
  timelineStatus(`Deleted layer “${layer.name}”.`);
}
function moveTimelineLayer(delta) {
  // delta +1 = up the stack (toward the viewer, AE order).
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) return;
  const index = relTimeline.layers.indexOf(layer);
  const next = index + delta;
  if (next < 0 || next >= relTimeline.layers.length) {
    timelineStatus(`“${layer.name}” is already at the ` +
      (delta > 0 ? "top" : "bottom") + " of the stack.");
    return;
  }
  relTimeline.layers.splice(index, 1);
  relTimeline.layers.splice(next, 0, layer);
  renderTimeline();
}
// ---- Transitions, markers, ripple trim (bundle 17) ----
// Mirrors amvfx.timeline: transition_in on the incoming layer
// (cross dissolve ramps opacity over what is below; dip fades
// below to black/white then fades in), markers are named
// navigation frames, ripple trim shifts downstream layers /
// keyframes / markers / cuts / total length together.
function timelineMarkers() {
  if (!relTimeline) return [];
  if (!Array.isArray(relTimeline.markers))
    relTimeline.markers = [];
  return relTimeline.markers;
}
function addTimelineMarker() {
  if (!relTimeline) {
    timelineStatus("Load a job first — no timeline to mark.");
    return null;
  }
  const frame = Math.min(relTimeline.frames - 1,
    Math.max(0, relPlayer.frame || 0));
  const markers = timelineMarkers();
  const taken = new Set(markers.map((m) => m.id));
  let n = markers.length + 1;
  while (taken.has("marker-" + n)) n++;
  const nameInput = $("rel-tl-marker-name");
  const name = (nameInput && nameInput.value.trim()) ||
    "Marker " + n;
  const marker = { id: "marker-" + n, frame, name,
                   color: "#ffd76a" };
  markers.push(marker);
  markers.sort((a, b) => a.frame - b.frame);
  if (nameInput) nameInput.value = "";
  renderTimeline();
  timelineStatus(`Marker “${marker.name}” at frame ${frame + 1}.`);
  return marker;
}
function deleteTimelineMarker(id) {
  const markers = timelineMarkers();
  const gone = markers.find((m) => m.id === id);
  relTimeline.markers = markers.filter((m) => m.id !== id);
  renderTimeline();
  if (gone) timelineStatus(
    `Deleted marker “${gone.name}” (frame ${gone.frame + 1}).`);
}
function gotoTimelineMarker(dir) {
  const markers = timelineMarkers();
  if (!markers.length) {
    timelineStatus("No markers yet — Add marker drops one " +
      "at the playhead.");
    return;
  }
  const frame = relPlayer.frame || 0;
  const target = dir > 0
    ? markers.find((m) => m.frame > frame) || markers[0]
    : [...markers].reverse()
        .find((m) => m.frame < frame) ||
      markers[markers.length - 1];
  seekRelPlayer(target.frame);
  timelineStatus(`Marker “${target.name}” — frame ` +
    `${target.frame + 1}.`);
}
function applyTimelineTransition() {
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) { timelineStatus("Select a layer first."); return; }
  const type = $("rel-tl-transition").value;
  if (!type) {
    layer.transition_in = null;
    renderTimeline();
    timelineStatus(`Transition removed from “${layer.name}”.`);
    return;
  }
  const duration = Math.floor(
    Number($("rel-tl-transition-frames").value));
  if (!Number.isFinite(duration) || duration < 1) {
    timelineStatus("Transition length must be at least " +
      "1 frame.");
    return;
  }
  if (duration > layer.duration_frames) {
    timelineStatus(`Transition of ${duration} frames is ` +
      `longer than “${layer.name}” ` +
      `(${layer.duration_frames} frames).`);
    return;
  }
  layer.transition_in = { type, duration_frames: duration,
                          easing: "smooth" };
  // Extend the clip ending exactly at this start under the
  // transition so there is an outgoing clip to blend from.
  const index = relTimeline.layers.indexOf(layer);
  let note = "no clip ends where it starts, so it fades " +
    "from what is below (black if nothing)";
  for (let i = index - 1; i >= 0; i--) {
    const below = relTimeline.layers[i];
    if (!below.guide && below.start_frame +
        below.duration_frames === layer.start_frame) {
      below.duration_frames += duration;
      note = `extended “${below.name}” by ${duration} ` +
        "frame(s) under it";
      break;
    }
  }
  renderTimeline();
  const label = { cross_dissolve: "Cross dissolve",
    dip_to_black: "Dip to black",
    dip_to_white: "Dip to white" }[type] || type;
  timelineStatus(`${label} (${duration}f) into ` +
    `“${layer.name}” — ${note}.`);
}
function rippleTimelineTrim(layer, edge, delta) {
  // delta = change in duration. Returns shifted count or an
  // error string. Same rules as amvfx.timeline.ripple_trim.
  if (!delta) return 0;
  if (layer.duration_frames + delta <= 0)
    return `ripple would leave “${layer.name}” with ` +
      `${layer.duration_frames + delta} frames`;
  if (edge === "head" && (layer.in_frame || 0) - delta < 0)
    return `ripple head trim would need media frame ` +
      `${(layer.in_frame || 0) - delta}; the clip has no ` +
      "earlier handle";
  const oldEnd = layer.start_frame + layer.duration_frames;
  if (edge === "head") layer.in_frame -= delta;
  layer.duration_frames += delta;
  let shifted = 0;
  for (const other of relTimeline.layers) {
    if (other === layer) continue;
    const trans = other.transition_in || {};
    const downstream = other.start_frame >= oldEnd ||
      (other.start_frame > layer.start_frame &&
       trans.duration_frames &&
       other.start_frame + trans.duration_frames >= oldEnd);
    if (!downstream) continue;
    other.start_frame += delta;
    shifted++;
    for (const kf of other.keyframes || [])
      if (kf.frame >= oldEnd) kf.frame += delta;
  }
  for (const marker of timelineMarkers())
    if (marker.frame >= oldEnd) marker.frame += delta;
  relTimeline.scene_cuts = (relTimeline.scene_cuts || [])
    .map((c) => c >= oldEnd ? c + delta : c)
    .filter((c) => c > 0 && c < relTimeline.frames + delta);
  relTimeline.frames += delta;
  relTimeline.markers = timelineMarkers()
    .filter((m) => m.frame >= 0 &&
            m.frame < relTimeline.frames);
  return shifted;
}
function applyRippleFromInspector() {
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) { timelineStatus("Select a layer first."); return; }
  const edge = $("rel-tl-ripple-edge").value;
  const delta = Math.floor(
    Number($("rel-tl-ripple-frames").value));
  if (!Number.isFinite(delta) || delta === 0) {
    timelineStatus("Ripple amount must be a non-zero whole " +
      "number of frames (negative trims, positive extends).");
    return;
  }
  const result = rippleTimelineTrim(layer, edge, delta);
  if (typeof result === "string") {
    timelineStatus(result + ".");
    return;
  }
  renderTimeline();
  timelineStatus(`Ripple ${edge} trim “${layer.name}” by ` +
    `${delta > 0 ? "+" : ""}${delta}f — ${result} downstream ` +
    `layer(s), markers and total length ` +
    `(${relTimeline.frames}f) shifted to keep sync.`);
}
function layerKeyframeDiamonds(layer) {
  const diamonds = [];
  for (const kf of layer.keyframes || [])
    if (Number.isFinite(Number(kf.frame)))
      diamonds.push({ frame: Number(kf.frame),
        title: `keyframe ${kf.property || ""} @ frame ` +
          `${Number(kf.frame) + 1}` });
  const settings = layer.relight_settings ||
    (relTimeline && relTimeline.relight_settings) || {};
  const anim = settings.animation;
  if ((layer.kind === "relight" || layer.kind === "light") &&
      anim && anim.end) {
    const start = layer.start_frame || 0;
    const duration = layer.duration_frames || 1;
    diamonds.push({ frame: start,
      title: "light animation start" });
    if (anim.mid)
      diamonds.push({
        frame: start + Math.round(
          (Number(anim.mid_at) || 0.5) * duration),
        title: "light animation mid keyframe" });
    diamonds.push({ frame: start + duration - 1,
      title: "light animation end" });
  }
  return diamonds;
}
function layerSummary(layer) {
  const bits = [`${layer.kind}`,
    `start ${layer.start_frame + 1}`,
    `in ${(layer.in_frame || 0) + 1}`,
    `${layer.duration_frames} frame(s)`,
    `blend ${layer.blend || "normal"}`,
    `opacity ${layer.opacity ?? 100}%`];
  if (layer.pass) bits.push(`pass ${layer.pass}`);
  if (layer.media) bits.push(`media ${layer.media}`);
  if (layer.transition_in)
    bits.push(`transition ${layer.transition_in.type} ` +
      `${layer.transition_in.duration_frames}f`);
  if (layer.guide) bits.push("guide (not rendered)");
  if (!layer.enabled) bits.push("disabled");
  const effects = layer.effects || [];
  if (effects.length)
    bits.push("effects: " + effects.map((e) =>
      typeof e === "string" ? e
        : `${e.type || "effect"}` +
          (e.value !== undefined ? `=${e.value}` : ""))
      .join(", "));
  if (layer.relight_settings) {
    const s = layer.relight_settings;
    const lights = (s.lights || [])
      .filter((l) => l.enabled).map((l) => l.name).join("+");
    bits.push("relight settings" +
      (lights ? ` (lights ${lights})` : "") +
      ((s.overlays || []).length
        ? `, ${s.overlays.length} overlay(s)` : ""));
  }
  if (layer.overlay)
    bits.push(`overlay ${layer.overlay.source} ` +
      `${layer.overlay.blend} ${layer.overlay.opacity}%`);
  return bits.join(" · ");
}
function renderTimeline() {
  const tracks = $("rel-timeline-tracks");
  const focusKey = captureFocusKey(tracks);
  const ruler = $("rel-timeline-ruler");
  const inspector = $("rel-timeline-inspector");
  if (!tracks || !ruler || !inspector) return;
  const total = relTimeline
    ? Math.max(1, relTimeline.frames || 1) : 1;
  applyTimelineZoom();
  // Ruler ticks: nice 1/2/5 steps that densify with zoom; the
  // last labels flip inward instead of overflowing the ruler.
  const step = timelineRulerStep(total, relTimelineZoom);
  let ticks = "";
  for (let f = 0; f < total; f += step) {
    const left = f / total * 100;
    ticks += `<span class="tl-tick${left > 92 ? " tl-tick-end" : ""}" ` +
      `style="left:${left}%">${f + 1}</span>`;
  }
  ruler.innerHTML = ticks;
  for (const marker of timelineMarkers()) {
    const tick = document.createElement("button");
    tick.type = "button";
    tick.className = "tl-marker-tick";
    tick.style.left = `${marker.frame / total * 100}%`;
    tick.title = `Marker “${marker.name}” — frame ` +
      `${marker.frame + 1} (click to seek)`;
    tick.setAttribute("aria-label", tick.title);
    tick.addEventListener("click", (e) => {
      e.stopPropagation();
      seekRelPlayer(marker.frame);
    });
    ruler.appendChild(tick);
  }
  const markerHost = $("rel-timeline-markers");
  if (markerHost) {
    markerHost.innerHTML = "";
    const markers = timelineMarkers();
    if (markers.length) {
      const label = document.createElement("b");
      label.textContent = "Markers";
      markerHost.appendChild(label);
    }
    for (const marker of markers) {
      const chip = document.createElement("span");
      chip.className = "tl-marker-chip";
      const go = document.createElement("button");
      go.type = "button";
      go.textContent = `${marker.name} · ${marker.frame + 1}`;
      go.title = `Seek to marker “${marker.name}”`;
      go.addEventListener("click", () =>
        seekRelPlayer(marker.frame));
      const del = document.createElement("button");
      del.type = "button"; del.textContent = "✕";
      del.title = `Delete marker “${marker.name}”`;
      del.setAttribute("aria-label", del.title);
      del.addEventListener("click", () =>
        deleteTimelineMarker(marker.id));
      chip.append(go, del);
      markerHost.appendChild(chip);
    }
  }
  tracks.innerHTML = "";
  if (!relTimeline || !(relTimeline.layers || []).length) {
    tracks.innerHTML = "<p class=\"hint\">No timeline yet — " +
      "load a job folder and its passes/source/relight layers " +
      "appear here.</p>";
    inspector.innerHTML = "";
    syncTimelinePlayhead(0);
    return;
  }
  // AE order: top of stack first.
  for (const layer of [...relTimeline.layers].reverse()) {
    const row = document.createElement("div");
    row.className = "tl-row" +
      (layer.id === relTimelineSelected ? " selected" : "");
    row.dataset.layerId = layer.id;
    const head = document.createElement("div");
    head.className = "tl-head";
    const eye = document.createElement("button");
    eye.type = "button"; eye.className = "eye-btn";
    eye.textContent = layer.enabled ? "👁" : "—";
    eye.title = `${layer.enabled ? "Disable" : "Enable"} ` +
      layer.name;
    eye.dataset.focusKey = "tl-eye:" + layer.id;
    eye.setAttribute("aria-pressed", String(!!layer.enabled));
    eye.addEventListener("click", () => {
      layer.enabled = !layer.enabled;
      renderTimeline();
    });
    const name = document.createElement("button");
    name.type = "button"; name.className = "tl-name";
    name.textContent = `${layer.name}` +
      (layer.guide ? " (guide)" : "");
    name.title = layerSummary(layer);
    name.dataset.focusKey = "tl:" + layer.id;
    name.addEventListener("click", () => {
      relTimelineSelected = layer.id;
      renderTimeline();
    });
    head.append(eye, name);
    const lane = document.createElement("div");
    lane.className = "tl-lane";
    const bar = document.createElement("div");
    bar.className = `tl-bar tl-kind-${layer.kind}` +
      (layer.enabled ? "" : " tl-disabled") +
      (layer.guide ? " tl-guide" : "");
    bar.dataset.layerId = layer.id;
    const place = () => {
      bar.style.left =
        `${(layer.start_frame || 0) / total * 100}%`;
      bar.style.width =
        `${Math.max(0.5, (layer.duration_frames || 1) /
          total * 100)}%`;
    };
    place();
    bar.innerHTML =
      "<span class=\"tl-trim tl-trim-left\" " +
      "data-trim=\"left\" title=\"Trim head " +
      "(Alt = ripple)\"></span>" +
      `<span class="tl-bar-label">${esc(layer.name)}</span>` +
      "<span class=\"tl-trim tl-trim-right\" " +
      "data-trim=\"right\" title=\"Trim tail " +
      "(Alt = ripple)\"></span>";
    if (layer.transition_in &&
        layer.transition_in.duration_frames) {
      const trans = document.createElement("span");
      trans.className = "tl-transition tl-transition-" +
        layer.transition_in.type;
      trans.style.width = `${Math.min(100,
        layer.transition_in.duration_frames /
        Math.max(1, layer.duration_frames) * 100)}%`;
      trans.title = `${layer.transition_in.type} ` +
        `${layer.transition_in.duration_frames}f`;
      bar.appendChild(trans);
    }
    for (const diamond of layerKeyframeDiamonds(layer)) {
      const mark = document.createElement("span");
      mark.className = "tl-keyframe";
      mark.title = diamond.title;
      const span = Math.max(1, layer.duration_frames || 1);
      mark.style.left = `${Math.min(100, Math.max(0,
        (diamond.frame - (layer.start_frame || 0)) /
        span * 100))}%`;
      bar.appendChild(mark);
    }
    bar.addEventListener("pointerdown", (e) => {
      relTimelineSelected = layer.id;
      const mode = e.target.dataset.trim
        ? "trim-" + e.target.dataset.trim : "move";
      const laneWidth = lane.getBoundingClientRect().width || 1;
      const startX = e.clientX;
      const orig = { start: layer.start_frame || 0,
        duration: layer.duration_frames || 1,
        inFrame: layer.in_frame || 0 };
      let lastDelta = 0;
      bar.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const delta = Math.round(
          (ev.clientX - startX) / laneWidth * total);
        lastDelta = delta;
        if (mode === "move") {
          layer.start_frame = Math.max(0, Math.min(
            total - 1, orig.start + delta));
        } else if (mode === "trim-left") {
          const shift = Math.max(-orig.inFrame, Math.min(
            orig.duration - 1, delta));
          layer.start_frame = Math.max(0, orig.start + shift);
          const applied = layer.start_frame - orig.start;
          layer.in_frame = orig.inFrame + applied;
          layer.duration_frames = orig.duration - applied;
        } else {
          layer.duration_frames = Math.max(1,
            orig.duration + delta);
        }
        place();
      };
      const up = (ev) => {
        bar.removeEventListener("pointermove", move);
        bar.removeEventListener("pointerup", up);
        bar.removeEventListener("pointercancel", up);
        if (ev && ev.altKey && mode !== "move" && lastDelta) {
          // Alt-trim = ripple: undo the plain trim, then
          // shift everything downstream by the same amount.
          layer.start_frame = orig.start;
          layer.duration_frames = orig.duration;
          layer.in_frame = orig.inFrame;
          const edge = mode === "trim-left" ? "head" : "tail";
          const delta = mode === "trim-left"
            ? -lastDelta : lastDelta;
          const result = rippleTimelineTrim(layer, edge, delta);
          renderTimeline();
          timelineStatus(typeof result === "string"
            ? result + "."
            : `Ripple ${edge} trim “${layer.name}” by ` +
              `${delta > 0 ? "+" : ""}${delta}f — ${result} ` +
              "downstream layer(s) shifted to keep sync.");
          return;
        }
        renderTimeline();
        timelineStatus(`“${layer.name}”: start frame ` +
          `${layer.start_frame + 1}, in ` +
          `${(layer.in_frame || 0) + 1}, ` +
          `${layer.duration_frames} frame(s).`);
      };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", up);
      bar.addEventListener("pointercancel", up);
      renderTimelineInspector();
      document.querySelectorAll(".tl-row").forEach((r) =>
        r.classList.toggle("selected",
          r.dataset.layerId === layer.id));
    });
    lane.appendChild(bar);
    row.append(head, lane);
    tracks.appendChild(row);
  }
  renderTimelineInspector();
  syncTimelinePlayhead();
  restoreFocusKey(tracks, focusKey);
}
function renderTimelineInspector() {
  const inspector = $("rel-timeline-inspector");
  if (!inspector) return;
  const layer = timelineLayer(relTimelineSelected);
  if (!layer) { inspector.innerHTML = ""; return; }
  inspector.innerHTML =
    `<b>${esc(layer.name)}</b> ` +
    `<span class="hint">${esc(layerSummary(layer))}</span>` +
    `<label>Blend <select id="rel-tl-blend">` +
    RELIGHT_BLEND_MODES.map((m) =>
      `<option value="${m}"${m === (layer.blend || "normal")
        ? " selected" : ""}>${m}</option>`).join("") +
    "</select></label>" +
    `<label>Opacity <input type="range" id="rel-tl-opacity" ` +
    `min="0" max="100" step="1" value="${layer.opacity ?? 100}">` +
    `<output id="rel-tl-opacity-value">${layer.opacity ?? 100}` +
    "</output></label>" +
    `<label class="check"><input type="checkbox" ` +
    `id="rel-tl-enabled"${layer.enabled ? " checked" : ""}> ` +
    "Enabled</label>" +
    `<label class="check"><input type="checkbox" ` +
    `id="rel-tl-guide"${layer.guide ? " checked" : ""}> ` +
    "Guide (not rendered)</label>" +
    `<label>Transition in <select id="rel-tl-transition">` +
    [["", "None"], ["cross_dissolve", "Cross dissolve"],
     ["dip_to_black", "Dip to black"],
     ["dip_to_white", "Dip to white"]].map(([v, label]) =>
      `<option value="${v}"${v ===
        ((layer.transition_in || {}).type || "")
        ? " selected" : ""}>${label}</option>`).join("") +
    "</select></label>" +
    `<label>Transition frames <input type="number" ` +
    `id="rel-tl-transition-frames" min="1" step="1" value="` +
    `${(layer.transition_in || {}).duration_frames || 12}">` +
    "</label>" +
    `<button type="button" id="rel-tl-transition-apply">` +
    "Apply transition</button>" +
    `<label>Ripple trim <select id="rel-tl-ripple-edge">` +
    `<option value="tail">tail</option>` +
    `<option value="head">head</option></select></label>` +
    `<label>by frames <input type="number" ` +
    `id="rel-tl-ripple-frames" step="1" value="-12" ` +
    `title="Negative trims, positive extends; downstream ` +
    `layers, markers and total length shift to keep sync">` +
    "</label>" +
    `<button type="button" id="rel-tl-ripple-apply">` +
    "Ripple trim</button>";
  $("rel-tl-blend").addEventListener("change", (e) => {
    layer.blend = e.target.value;
    if (layer.overlay) layer.overlay.blend = e.target.value;
    renderTimeline();
  });
  $("rel-tl-opacity").addEventListener("input", (e) => {
    layer.opacity = Number(e.target.value);
    if (layer.overlay) layer.overlay.opacity = layer.opacity;
    $("rel-tl-opacity-value").textContent = e.target.value;
  });
  $("rel-tl-opacity").addEventListener("change", renderTimeline);
  $("rel-tl-enabled").addEventListener("change", (e) => {
    layer.enabled = e.target.checked;
    renderTimeline();
  });
  $("rel-tl-guide").addEventListener("change", (e) => {
    layer.guide = e.target.checked;
    renderTimeline();
  });
  $("rel-tl-transition-apply").addEventListener("click",
    applyTimelineTransition);
  $("rel-tl-ripple-apply").addEventListener("click",
    applyRippleFromInspector);
}
async function refreshTimelineLibrary() {
  const host = $("rel-timeline-library");
  if (!host) return;
  let r;
  try { r = await api("GET", "/api/timelines"); }
  catch (e) { r = { error: e.message }; }
  host.innerHTML = "";
  if (!r || r.error) {
    host.innerHTML = "<span class=\"hint\">Library unavailable: " +
      esc((r && r.error) || "no reply") + "</span>";
    return;
  }
  const entries = r.timelines || [];
  if (!entries.length)
    host.innerHTML = "<span class=\"hint\">No saved timelines " +
      "yet — Save to Library keeps this edit.</span>";
  for (const entry of entries) {
    const row = document.createElement("span");
    row.className = "tl-library-row";
    const load = document.createElement("button");
    load.type = "button";
    load.textContent = `${entry.name} (${entry.frames ?? "?"}f)`;
    load.title = `Load “${entry.name}”` +
      (entry.job_dir ? ` — job ${entry.job_dir}` : "");
    load.addEventListener("click", async () => {
      const got = await api("GET",
        "/api/timelines/" + encodeURIComponent(entry.id))
        .catch((e) => ({ error: e.message }));
      if (!got || got.error || !got.timeline) {
        timelineStatus("Load failed: " +
          ((got && got.error) || "no timeline returned"));
        return;
      }
      relTimelineZoom = 1;
      relTimeline = got.timeline;
      relTimelineSelected =
        (relTimeline.layers[relTimeline.layers.length - 1] || {})
          .id || "";
      if (relTimeline.job_dir)
        $("rel-job").value = relTimeline.job_dir;
      const settings = relTimeline.relight_settings ||
        ((relTimeline.layers || []).find(
          (l) => l.kind === "relight") || {}).relight_settings;
      if (settings)
        applySettingsToSliders(settings, relTimeline.name, "");
      renderTimeline();
      timelineStatus(`Loaded “${entry.name}” from the library.`);
      liveRelight();
    });
    const del = document.createElement("button");
    del.type = "button"; del.textContent = "✕";
    del.title = `Delete “${entry.name}” from the library`;
    del.setAttribute("aria-label", del.title);
    del.addEventListener("click", async () => {
      const gone = await api("POST", "/api/timelines/delete",
        { id: entry.id }).catch((e) => ({ error: e.message }));
      timelineStatus(gone && gone.error
        ? "Delete failed: " + gone.error
        : `Deleted “${entry.name}” from the library.`);
      refreshTimelineLibrary();
    });
    row.append(load, del);
    host.appendChild(row);
  }
  for (const err of r.errors || []) {
    const note = document.createElement("span");
    note.className = "pill warn";
    note.textContent = `${err.file}: ${err.error}`;
    host.appendChild(note);
  }
}
async function saveTimelineToLibrary() {
  if (!relTimeline) {
    timelineStatus("Load a job first — there is no timeline " +
      "to save yet.");
    return;
  }
  syncTimelineFromStudio();
  const nameInput = $("rel-timeline-name");
  const name = (nameInput && nameInput.value.trim()) ||
    relTimeline.name;
  const r = await api("POST", "/api/timelines/save",
    { timeline: relTimeline, name })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.saved) {
    timelineStatus("Save failed: " +
      ((r && r.error) ||
       "the engine reply did not confirm a saved timeline"));
    return;
  }
  timelineStatus(`Saved “${r.saved.name}” to the timeline ` +
    `library (${r.saved.layer_count} layer(s)).`);
  refreshTimelineLibrary();
}
async function renderTimelineJob() {
  if (!relTimeline) {
    timelineStatus("Load a job first — there is no timeline " +
      "to render yet.");
    return;
  }
  if (relJobBusy) { relJobBusyNote(); return; }
  syncTimelineFromStudio();
  const job = $("rel-job").value.trim() ||
    relTimeline.job_dir || "";
  setRelJobBusy(true);
  try {
    timelineStatus("Rendering timeline…");
    const started = await api("POST", "/api/timeline/render",
      { timeline: relTimeline, job_dir: job,
        frame_range: workAreaPayload(job) })
      .catch((e) => ({ error: e.message }));
    if (!started || started.error || !started.job_id) {
      // Older engine without the route: save + say so, never
      // pretend a render happened.
      await saveTimelineToLibrary();
      timelineStatus("Timeline render route unavailable (" +
        ((started && started.error) || "no job started") +
        ") — timeline saved to the library instead; render it " +
        "with: python -m amvfx timeline render <saved>.json " +
        "-o <out folder>");
      return;
    }
    const bar = $("rel-progress");
    // Hand-polled, unlike runJob: it kept the previous job's
    // done/error class and its live Cancel button (old closure),
    // painted unclamped/non-monotonic percents, and a single
    // transient poll failure abandoned a still-running render.
    bar.hidden = false;
    bar.classList.remove("done", "error");
    if (typeof clearJobFailure === "function")
      clearJobFailure(bar);
    const staleCancel = bar.querySelector(".progress-cancel");
    if (staleCancel) { staleCancel.hidden = true;
                       staleCancel.disabled = true;
                       staleCancel.onclick = null; }
    const barSeq = (bar._jobSeq = (bar._jobSeq || 0) + 1);
    let shownPercent = 0, pollFails = 0;
    const paintBar = (percent, stageText) => {
      const n = Number(percent);
      if (Number.isFinite(n))
        shownPercent = Math.max(shownPercent,
          Math.min(100, Math.max(0, Math.round(n))));
      bar.querySelector(".progress-fill").style.width =
        shownPercent + "%";
      bar.querySelector(".progress-pct").textContent =
        shownPercent + "%";
      if (stageText)
        bar.querySelector(".progress-stage").textContent = stageText;
      bar.setAttribute("aria-valuenow", String(shownPercent));
    };
    paintBar(2, "Rendering timeline…");
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 400));
      let poll;
      try {
        poll = await api("GET",
          "/api/job?id=" + encodeURIComponent(started.job_id));
        pollFails = 0;
      } catch (e) {
        if (++pollFails >= 20) {
          bar.classList.add("error");
          paintBar(shownPercent, "Lost contact with the engine");
          timelineStatus("Timeline render — lost contact with " +
            "the AMVFX engine; the render may still be running, " +
            "so check the output folder before rendering again.");
          return;
        }
        continue;
      }
      // Errored jobs carry `error` AND status: checking error
      // first reported every failure as a poll failure and
      // never reached the status branch below.
      if (!poll || (poll.error && !poll.status)) {
        bar.classList.add("error");
        timelineStatus("Timeline render poll failed: " +
          ((poll && poll.error) || "no reply"));
        return;
      }
      paintBar(poll.percent, poll.stage || "Rendering timeline…");
      if (poll.status === "done") {
        const result = poll.result || {};
        timelineStatus(`Timeline rendered: ${result.frames} ` +
          `frame(s)` +
          (result.frame_range &&
           (result.frame_range.start > 0 ||
            result.frame_range.end + 1 < relTimeline.frames)
            ? ` (work area frames ` +
              `${result.frame_range.start + 1}-` +
              `${result.frame_range.end + 1})` : "") +
          ` in ${result.out_dir}` +
          (result.audio ? ` · audio: ${result.audio.note}` : "") +
          ((result.warnings || []).length
            ? ` · ⚠ ${result.warnings.join("; ")}` : ""));
        $("rel-status").textContent =
          `Timeline rendered to ${result.out_dir}.`;
        bar.classList.add("done");
        paintBar(100, "Done");
        setTimeout(() => {
          if (bar._jobSeq === barSeq) bar.hidden = true;
        }, 1600);
        return;
      }
      if (poll.status === "error" ||
          poll.status === "cancelled") {
        bar.classList.add("error");
        paintBar(poll.percent,
          poll.status === "cancelled" ? "Cancelled" : "Error");
        timelineStatus("Timeline render failed: " +
          (poll.error || poll.status));
        return;
      }
    }
  } finally { setRelJobBusy(false); }
}

// Send to After Effects (WIP, v0.254.0; Blender/Resolve
// file route v0.255.0): POST the current
// timeline to /api/transfer/ae. The engine writes a mailbox
// entry + generated transfer script and invokes the running
// AE; "sent" is only claimed when AE's result file confirms
// the comp was built -- otherwise the fallback script path and
// hand-run instructions are shown verbatim.
async function sendTimelineToAe() {
  const statusEl = $("rel-send-ae-status");
  const setStatus = (msg) => {
    if (statusEl) statusEl.textContent = msg;
    timelineStatus(msg);
  };
  if (!relTimeline) {
    setStatus("Load a job first — there is no timeline to " +
              "send to After Effects yet.");
    return;
  }
  syncTimelineFromStudio();
  const btn = $("rel-send-ae");
  if (btn) btn.disabled = true;
  setStatus("Sending timeline to After Effects (WIP)…");
  try {
    const r = await api("POST", "/api/transfer/ae",
      { timeline: relTimeline })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      setStatus("Send to After Effects failed: " +
        ((r && r.error) || "no reply from the engine") +
        " — nothing was sent.");
      return;
    }
    if (r.sent) {
      setStatus(`Sent to After Effects: comp “${r.comp}” ` +
        `built (${r.created} layer(s)` +
        ((r.skipped || []).length
          ? `, skipped ${r.skipped.join(", ")}` : "") + ")" +
        ((r.notes || []).length
          ? `. Notes: ${r.notes.join("; ")}` : "."));
    } else {
      setStatus(`Not sent: ${r.reason}. ${r.instructions} ` +
        `Fallback script: ${r.fallback_path}`);
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}


// Send to Blender/Resolve (WIP, v0.255.0): file-route hand-off
// via POST /api/transfer/file -- the engine writes
// amvfx_timeline.json into the job folder and returns the
// written paths + host instructions. It never claims sent:
// Blender/Resolve build the stack when the user runs the
// add-on/script there.
async function sendTimelineToFileHost(host, label) {
  const statusEl = $("rel-send-file-status");
  const setStatus = (msg) => {
    if (statusEl) statusEl.textContent = msg;
    timelineStatus(msg);
  };
  const job = $("rel-job").value.trim();
  if (!relTimeline || !job) {
    setStatus(`Load a job first — there is no timeline to ` +
              `write for ${label} yet.`);
    return;
  }
  syncTimelineFromStudio();
  const btn = $(`rel-send-${host}`);
  if (btn) btn.disabled = true;
  setStatus(`Writing timeline for ${label} (WIP)…`);
  try {
    const r = await api("POST", "/api/transfer/file",
      { host, job_dir: job, timeline: relTimeline })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      setStatus(`Send to ${label} failed: ` +
        ((r && r.error) || "no reply from the engine") +
        " — nothing was written.");
      return;
    }
    setStatus(`Timeline written for ${label} (not sent — ` +
      `file hand-off): ${(r.paths || []).join(", ")}. ` +
      `${r.instructions}`);
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ---- Studio construction ------------------------------------------
function buildMblLayout() {
  const panel = document.querySelector("#section-relight .panel");
  if (!panel || panel.querySelector(".mbl-grid")) return;
  panel.classList.add("relight-studio");
  const grid = document.createElement("div");
  grid.className = "mbl-grid";
  const looks = document.createElement("div");
  looks.className = "mbl-looks";
  looks.id = "rel-looks-column";
  const centre = document.createElement("div");
  centre.className = "mbl-centre";
  centre.id = "rel-centre-column";
  const tools = document.createElement("div");
  tools.className = "mbl-tools";
  tools.id = "rel-tools-column";
  const previews = $("rel-previews");
  const player = $("rel-player");
  const jobRow = $("rel-job").closest(".row");
  jobRow.after(grid);
  grid.append(looks, centre, tools);

  // Looks: header (previews button moved here) + status + cards.
  const looksHead = document.createElement("div");
  looksHead.className = "studio-col-head";
  looksHead.innerHTML = "<h3>Looks</h3>";
  looksHead.appendChild($("rel-previews-btn"));
  const looksStatus = document.createElement("p");
  looksStatus.className = "hint";
  looksStatus.id = "rel-looks-status";
  looksStatus.setAttribute("role", "status");
  looksStatus.setAttribute("aria-live", "polite");
  const lookSearch = document.createElement("input");
  lookSearch.id = "rel-look-search";
  lookSearch.type = "search";
  lookSearch.placeholder = "Search looks…";
  lookSearch.setAttribute("aria-label",
    "Search relight looks by name, category or description");
  lookSearch.addEventListener("input", () => {
    relLookSearch = lookSearch.value;
    applyLookFilter();
  });
  const lookCats = document.createElement("div");
  lookCats.id = "rel-look-cats";
  lookCats.className = "look-cats";
  lookCats.setAttribute("role", "group");
  lookCats.setAttribute("aria-label", "Look categories");
  looks.append(looksHead, lookSearch, lookCats, looksStatus,
    previews);

  // Centre: persistent toolbar (Live + Render always here),
  // large preview, collapsible scopes, progress/status/result.
  const toolbar = document.createElement("div");
  toolbar.className = "studio-toolbar";
  toolbar.id = "rel-centre-toolbar";
  toolbar.appendChild($("rel-live").closest("label"));
  const selectedChip = document.createElement("button");
  selectedChip.type = "button";
  selectedChip.id = "rel-selected-light";
  selectedChip.className = "rel-selected-light";
  selectedChip.textContent = "☀ key";
  selectedChip.addEventListener("click", () =>
    selectLight(relightSelectedLight, true));
  toolbar.appendChild(selectedChip);
  toolbar.appendChild($("rel-render"));
  if ($("rel-queue-render"))
    toolbar.appendChild($("rel-queue-render"));
  const scopesToggle = document.createElement("button");
  scopesToggle.type = "button";
  scopesToggle.id = "rel-scopes-toggle";
  scopesToggle.textContent = "Scopes";
  scopesToggle.setAttribute("aria-pressed", "false");
  toolbar.appendChild(scopesToggle);
  centre.appendChild(toolbar);
  centre.appendChild(player);
  const scopesWrap = document.createElement("details");
  scopesWrap.id = "rel-scopes-wrap";
  scopesWrap.innerHTML = "<summary>Scopes</summary>";
  const scopeMode = document.createElement("label");
  scopeMode.className = "rel-scope-mode";
  scopeMode.innerHTML = "Scope " +
    '<select id="rel-scope-mode" aria-label="Scope mode">' +
    '<option value="histogram">RGB histogram</option>' +
    '<option value="waveform">Luma waveform</option></select>';
  scopesWrap.append(scopeMode, $("rel-scopes"));
  scopeMode.querySelector("select")
    .addEventListener("change", () => {
      const ov = $("rel-overlay");
      if (ov && ov.naturalWidth) drawRelightScopes(ov);
    });
  centre.appendChild(scopesWrap);
  const holdBtn = document.createElement("button");
  holdBtn.type = "button";
  holdBtn.id = "rel-hold-before";
  holdBtn.textContent = "Hold: before";
  holdBtn.title = "Press and hold to see the source frame " +
    "before relighting (release returns to the relit preview)";
  holdBtn.setAttribute("aria-pressed", "false");
  holdBtn.addEventListener("pointerdown", (e) => {
    e.preventDefault(); setRelHoldBefore(true); });
  for (const ev of ["pointerup", "pointerleave",
                    "pointercancel", "blur"])
    holdBtn.addEventListener(ev, () => setRelHoldBefore(false));
  holdBtn.addEventListener("keydown", (e) => {
    if ((e.key === " " || e.key === "Enter") && !e.repeat) {
      e.preventDefault(); setRelHoldBefore(true);
    }
  });
  holdBtn.addEventListener("keyup", (e) => {
    if (e.key === " " || e.key === "Enter")
      setRelHoldBefore(false);
  });
  toolbar.appendChild(holdBtn);
  scopesToggle.addEventListener("click", () => {
    scopesWrap.open = !scopesWrap.open;
    scopesToggle.setAttribute("aria-pressed",
      String(scopesWrap.open));
    if (typeof queuePanelSave === "function")
      queuePanelSave(panelKeyFor(scopesWrap), scopesWrap.open);
  });
  centre.append($("rel-progress"), $("rel-status"),
    $("rel-result"));

  // Tools: tabs at the TOP, search, tab panels with groups.
  const tabBar = document.createElement("div");
  tabBar.className = "rel-tool-tabs";
  tabBar.id = "rel-tool-tabs";
  tabBar.setAttribute("role", "tablist");
  tabBar.setAttribute("aria-label", "Relight tools");
  const search = document.createElement("input");
  search.id = "rel-tool-search";
  search.type = "search";
  search.placeholder = "Search tools…";
  search.setAttribute("aria-label",
    "Search relight tools across all tabs");
  search.addEventListener("input", applyToolSearch);
  // Light tools grid (MBL Tools grammar): one deck of named
  // tools; clicking swaps the inspector tab/group below it.
  const toolsGrid = document.createElement("div");
  toolsGrid.id = "rel-tools-grid";
  toolsGrid.className = "rel-tools-grid";
  toolsGrid.setAttribute("role", "group");
  toolsGrid.setAttribute("aria-label", "Light tools");
  const REL_TOOLS = [
    ["Lights", "lights", "Light list"],
    ["Key light", "lights", "Key light"],
    ["Fill / rim", "lights", "Fill / rim / back"],
    ["Gobo & rays", "lights", "Gobo & rays"],
    ["Animation", "lights", "Animation"],
    ["Colour", "colour", "Colour"],
    ["Effects", "effects", "Effects"],
    ["Overlays", "effects", "Overlay layers"],
    ["Matte", "matte", "Matte & passes"],
    ["Plate", "matte", "Character plate"],
    ["Lens", "lens", "Lens"],
    ["Post", "post", "Post"],
    ["Export", "export", "Export"],
    ["Preset", "export", "Custom preset"]];
  for (const [label, stage, group] of REL_TOOLS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "rel-tool-cell";
    b.textContent = label;
    b.dataset.toolStage = stage;
    b.dataset.toolGroup = group;
    b.setAttribute("aria-pressed",
      String(stage === currentRelightStage));
    b.addEventListener("click", () => {
      selectRelightStage(stage);
      const body = groupBody(stage, group);
      const grp = body && body.closest(".rel-tool-group");
      if (grp) {
        grp.parentElement.querySelectorAll(".rel-tool-group")
          .forEach((g) => { g.open = g === grp; });
        grp.scrollIntoView({ block: "nearest" });
      }
    });
    toolsGrid.appendChild(b);
  }
  tools.append(toolsGrid, tabBar, search);
  const staging = document.createElement("div");
  staging.id = "rel-tool-staging";
  staging.hidden = true;
  tools.appendChild(staging);
  for (const [stage, label] of RELIGHT_STAGES) {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.id = "rel-tab-" + stage;
    tab.dataset.stage = stage;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "rel-tabpanel-" + stage);
    tab.setAttribute("aria-selected",
      String(stage === currentRelightStage));
    tab.textContent = label;
    tab.addEventListener("click", () =>
      selectRelightStage(stage));
    tabBar.appendChild(tab);
    const panelEl = document.createElement("div");
    panelEl.className = "rel-tabpanel";
    panelEl.id = "rel-tabpanel-" + stage;
    panelEl.dataset.stage = stage;
    panelEl.setAttribute("role", "tabpanel");
    panelEl.setAttribute("aria-labelledby", "rel-tab-" + stage);
    for (const [groupIndex, group] of
         RELIGHT_GROUPS[stage].entries()) {
      const details = document.createElement("details");
      details.className = "rel-tool-group";
      details.dataset.relStagePanel = stage;
      details.dataset.relGroup = group;
      // Selective-open: only the first group per tab starts
      // expanded; dirty badges flag changes in closed groups.
      details.open = groupIndex === 0;
      details.innerHTML =
        `<summary>${esc(group)} ` +
        "<span class=\"dirty-badge\" hidden></span></summary>" +
        "<div class=\"rel-group-body sliders\"></div>";
      panelEl.appendChild(details);
    }
    tools.appendChild(panelEl);
  }
  tabBar.addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"]
        .includes(e.key)) return;
    const tabs = [...tabBar.querySelectorAll("[role='tab']")];
    const index = tabs.findIndex(
      (t) => t.dataset.stage === currentRelightStage);
    const next = e.key === "Home" ? 0
      : e.key === "End" ? tabs.length - 1
      : (index + (e.key === "ArrowRight" ? 1 : -1) +
         tabs.length) % tabs.length;
    e.preventDefault();
    selectRelightStage(tabs[next].dataset.stage);
    tabs[next].focus();
  });

  // Light list + editor at the top of the Lights tab.
  const lightWrap = document.createElement("div");
  lightWrap.id = "rel-light-list-wrap";
  lightWrap.innerHTML =
    "<div id=\"rel-light-list\"></div>" +
    "<div class=\"row studio-btn-row\">" +
    "<button type=\"button\" id=\"rel-light-add\">Add light</button>" +
    "<button type=\"button\" id=\"rel-light-duplicate\">" +
    "Duplicate</button>" +
    "<button type=\"button\" id=\"rel-light-delete\">Delete</button>" +
    "</div>" +
    "<div class=\"row studio-btn-row\" id=\"rel-light-align\" " +
    "aria-label=\"Align selected light\">" +
    ["left", "centre", "right", "top", "middle", "bottom",
     "mirror", "distribute", "snap45"].map((a) =>
      `<button type="button" data-align="${a}">` +
      `${a === "snap45" ? "Snap 45°" : a}</button>`).join("") +
    "</div>" +
    "<div id=\"rel-light-editor\">" +
    "<h4 id=\"rel-le-title\">key light</h4>" +
    "<div class=\"rel-light-tabs\" role=\"tablist\" " +
    "aria-label=\"Light editor\">" +
    [["position", "Position"], ["colour", "Colour"],
     ["beam", "Beam"]].map(([id, label]) =>
      `<button type="button" role="tab" data-light-tab="${id}"` +
      ` aria-selected="${id === relLightEditorTab}">` +
      `${label}</button>`).join("") +
    "</div>" +
    "<div data-light-panel=\"position\" class=\"sliders\">" +
    "<div class=\"light-gizmo-wrap\">" +
    "<canvas id=\"rel-light-gizmo\" width=\"264\" height=\"176\" " +
    "tabindex=\"0\" role=\"slider\" " +
    "aria-label=\"Light orbit pad — drag to orbit the selected " +
    "light around the character, shift-drag or wheel for " +
    "distance, arrow keys nudge, double-click resets to " +
    "front-top\"></canvas>" +
    "<p class=\"hint light-gizmo-readout\" " +
    "id=\"rel-light-gizmo-readout\" role=\"status\"></p>" +
    "<p class=\"hint\">Orbit pad: front is toward camera " +
    "(azimuth 0°), right 90°, back 180° — hollow dots are " +
    "behind the character. Drag orbits, click a dot selects " +
    "that light, Shift-drag / wheel = distance.</p></div>" +
    "<label><span class=\"slider-head\">Azimuth " +
    "<output class=\"slider-value\" id=\"rel-le-az-value\" " +
    "for=\"rel-le-az\"></output></span>" +
    "<input type=\"range\" id=\"rel-le-az\" " +
    "min=\"0\" max=\"360\" step=\"1\"></label>" +
    "<label><span class=\"slider-head\">Elevation " +
    "<output class=\"slider-value\" id=\"rel-le-el-value\" " +
    "for=\"rel-le-el\"></output></span>" +
    "<input type=\"range\" id=\"rel-le-el\" " +
    "min=\"-60\" max=\"90\" step=\"1\"></label>" +
    "<label><span class=\"slider-head\">Distance " +
    "<output class=\"slider-value\" " +
    "id=\"rel-le-distance-value\" for=\"rel-le-distance\">" +
    "</output></span>" +
    "<input type=\"range\" id=\"rel-le-distance\" " +
    "min=\"0.2\" max=\"6\" step=\"0.05\"></label>" +
    "</div>" +
    "<div data-light-panel=\"colour\" class=\"sliders\" hidden>" +
    "<label><span class=\"slider-head\">Intensity " +
    "<output class=\"slider-value\" " +
    "id=\"rel-le-intensity-value\" for=\"rel-le-intensity\">" +
    "</output></span><input type=\"range\" " +
    "id=\"rel-le-intensity\" min=\"0\" max=\"3\" step=\"0.05\">" +
    "</label>" +
    "<label>Colour <input type=\"color\" id=\"rel-le-color\">" +
    "</label></div>" +
    "<div data-light-panel=\"beam\" class=\"sliders\" hidden>" +
    "<label>Kind <select id=\"rel-le-kind\">" +
    "<option value=\"point\">Point</option>" +
    "<option value=\"spot\">Spot</option>" +
    "<option value=\"rim\">Rim</option></select></label>" +
    "<label><span class=\"slider-head\">Falloff radius " +
    "<output class=\"slider-value\" id=\"rel-le-radius-value\" " +
    "for=\"rel-le-radius\"></output></span>" +
    "<input type=\"range\" " +
    "id=\"rel-le-radius\" min=\"0.2\" max=\"6\" step=\"0.05\">" +
    "</label>" +
    "<label><span class=\"slider-head\">Wrap " +
    "<output class=\"slider-value\" id=\"rel-le-wrap-value\" " +
    "for=\"rel-le-wrap\"></output></span>" +
    "<input type=\"range\" id=\"rel-le-wrap\" " +
    "min=\"0\" max=\"1\" step=\"0.01\"></label>" +
    "<label><span class=\"slider-head\">Cone angle " +
    "<output class=\"slider-value\" id=\"rel-le-cone-value\" " +
    "for=\"rel-le-cone\"></output></span>" +
    "<input type=\"range\" id=\"rel-le-cone\" " +
    "min=\"1\" max=\"180\" step=\"1\"></label>" +
    "<label><span class=\"slider-head\">Cone softness " +
    "<output class=\"slider-value\" " +
    "id=\"rel-le-cone-softness-value\" " +
    "for=\"rel-le-cone-softness\"></output></span>" +
    "<input type=\"range\" " +
    "id=\"rel-le-cone-softness\" min=\"0\" max=\"1\" " +
    "step=\"0.01\"></label>" +
    "<label>Light linking <select id=\"rel-le-link\">" +
    "<option value=\"both\">Both (subject + background)</option>" +
    "<option value=\"subject\">Subject only</option>" +
    "<option value=\"background\">Background only</option>" +
    "</select></label>" +
    "<p class=\"hint\" id=\"rel-le-cone-hint\"></p></div></div>";
  groupBody("lights", "Light list").appendChild(lightWrap);
  $("rel-light-add").addEventListener("click", () => addLight());
  $("rel-light-duplicate").addEventListener("click", () =>
    addLight(selectedLight()));
  $("rel-light-delete").addEventListener("click",
    deleteSelectedLight);
  lightWrap.querySelectorAll("[data-align]").forEach((b) =>
    b.addEventListener("click", () =>
      alignSelectedLight(b.dataset.align)));
  lightWrap.querySelectorAll("[data-light-tab]").forEach((b) =>
    b.addEventListener("click", () => {
      relLightEditorTab = b.dataset.lightTab;
      syncLightEditor();
    }));
  const leFields = { "rel-le-az": ["azimuth", Number],
    "rel-le-el": ["elevation", Number],
    "rel-le-distance": ["distance", Number],
    "rel-le-intensity": ["intensity", Number],
    "rel-le-color": ["color", String],
    "rel-le-radius": ["radius", Number],
    "rel-le-wrap": ["wrap", Number],
    "rel-le-cone": ["cone_angle", Number],
    "rel-le-cone-softness": ["cone_softness", Number],
    "rel-le-kind": ["kind", String],
    "rel-le-link": ["link", String] };
  for (const [id, [field, coerce]] of Object.entries(leFields))
    $(id).addEventListener("input", (e) =>
      lightEditorChanged(field, coerce(e.target.value)));

  // Overlay layers in the Effects tab.
  const overlayWrap = document.createElement("div");
  overlayWrap.id = "rel-overlay-wrap";
  overlayWrap.innerHTML =
    "<div id=\"rel-overlay-list\"></div>" +
    "<div class=\"row studio-btn-row\">" +
    "<button type=\"button\" id=\"rel-overlay-add-gradient\">" +
    "Add gradient</button>" +
    "<button type=\"button\" id=\"rel-overlay-add-solid\">" +
    "Add solid</button>" +
    "<button type=\"button\" id=\"rel-overlay-add-image\">" +
    "Add image</button></div>" +
    "<div class=\"row studio-btn-row\">" +
    "<button type=\"button\" id=\"rel-overlay-duplicate\">" +
    "Duplicate</button>" +
    "<button type=\"button\" id=\"rel-overlay-delete\">" +
    "Delete</button>" +
    "<button type=\"button\" id=\"rel-overlay-up\">Up</button>" +
    "<button type=\"button\" id=\"rel-overlay-down\">Down</button>" +
    "</div>" +
    "<div id=\"rel-overlay-editor\" hidden>" +
    "<h4 id=\"rel-ov-title\">overlay</h4><div class=\"sliders\">" +
    "<label>Source <select id=\"rel-ov-source\">" +
    "<option value=\"gradient\">Gradient</option>" +
    "<option value=\"solid\">Solid</option>" +
    "<option value=\"image\">Image</option></select></label>" +
    "<label>Image path <input id=\"rel-ov-path\" " +
    "placeholder=\"/path/to/overlay.png\"></label>" +
    "<label>Colour <input type=\"color\" id=\"rel-ov-color\">" +
    "</label>" +
    "<label>Colour 2 <input type=\"color\" id=\"rel-ov-color2\">" +
    "</label>" +
    "<label>Gradient <select id=\"rel-ov-gradient\">" +
    "<option value=\"linear\">Linear</option>" +
    "<option value=\"radial\">Radial</option></select></label>" +
    "<label>Gradient angle <input type=\"range\" " +
    "id=\"rel-ov-angle\" min=\"-180\" max=\"180\" step=\"1\">" +
    "</label>" +
    "<label>Blend mode <select id=\"rel-ov-blend\">" +
    RELIGHT_BLEND_MODES.map((m) =>
      `<option value="${m}">${m}</option>`).join("") +
    "</select></label>" +
    "<label>Opacity % <input type=\"range\" id=\"rel-ov-opacity\" " +
    "min=\"0\" max=\"100\" step=\"1\"></label>" +
    "<label>Scale <input type=\"range\" id=\"rel-ov-scale\" " +
    "min=\"0.05\" max=\"4\" step=\"0.01\"></label>" +
    "<label>X <input type=\"range\" id=\"rel-ov-x\" min=\"-1\" " +
    "max=\"2\" step=\"0.01\"></label>" +
    "<label>Y <input type=\"range\" id=\"rel-ov-y\" min=\"-1\" " +
    "max=\"2\" step=\"0.01\"></label>" +
    "<label>Rotation <input type=\"range\" id=\"rel-ov-rotation\" " +
    "min=\"-180\" max=\"180\" step=\"1\"></label>" +
    "</div></div>";
  groupBody("effects", "Overlay layers").appendChild(overlayWrap);
  for (const source of ["gradient", "solid", "image"])
    $("rel-overlay-add-" + source).addEventListener("click", () => {
      const overlay = defaultOverlay(source);
      relightOverlays.push(overlay);
      relightSelectedOverlay = overlay.id;
      overlayChanged();
    });
  $("rel-overlay-duplicate").addEventListener("click", () => {
    const overlay = selectedOverlay();
    if (!overlay) return;
    const copy = { ...overlay,
      id: defaultOverlay(overlay.source).id };
    relightOverlays.splice(
      relightOverlays.indexOf(overlay) + 1, 0, copy);
    relightSelectedOverlay = copy.id;
    overlayChanged();
  });
  $("rel-overlay-delete").addEventListener("click", () => {
    const overlay = selectedOverlay();
    if (!overlay) return;
    relightOverlays = relightOverlays
      .filter((o) => o.id !== overlay.id);
    relightSelectedOverlay =
      (relightOverlays[0] || {}).id || "";
    overlayChanged();
  });
  const moveOverlay = (delta) => {
    const overlay = selectedOverlay();
    if (!overlay) return;
    const index = relightOverlays.indexOf(overlay);
    const next = index + delta;
    if (next < 0 || next >= relightOverlays.length) return;
    relightOverlays.splice(index, 1);
    relightOverlays.splice(next, 0, overlay);
    overlayChanged();
  };
  $("rel-overlay-up").addEventListener("click", () =>
    moveOverlay(1));
  $("rel-overlay-down").addEventListener("click", () =>
    moveOverlay(-1));
  const ovFields = { "rel-ov-source": ["source", String],
    "rel-ov-path": ["path", String],
    "rel-ov-color": ["color", String],
    "rel-ov-color2": ["color2", String],
    "rel-ov-gradient": ["gradient", String],
    "rel-ov-angle": ["angle", Number],
    "rel-ov-blend": ["blend", String],
    "rel-ov-opacity": ["opacity", Number],
    "rel-ov-scale": ["scale", Number],
    "rel-ov-x": ["x", Number], "rel-ov-y": ["y", Number],
    "rel-ov-rotation": ["rotation", Number] };
  for (const [id, [field, coerce]] of Object.entries(ovFields))
    $(id).addEventListener("input", (e) => {
      const overlay = selectedOverlay();
      if (!overlay) return;
      overlay[field] = coerce(e.target.value);
      renderOverlayList(); refreshDirtyBadges();
      queueLiveRelight();
    });

  // Send to After Effects (WIP) in the Export tab.
  const sendAeWrap = document.createElement("div");
  sendAeWrap.id = "rel-send-ae-wrap";
  sendAeWrap.dataset.relStage = "export";
  sendAeWrap.dataset.relGroup = "Export";
  sendAeWrap.innerHTML =
    "<button type=\"button\" id=\"rel-send-ae\" " +
    "class=\"primary\">Send to After Effects (WIP)</button>" +
    "<p class=\"hint\" id=\"rel-send-ae-status\" " +
    "role=\"status\" aria-live=\"polite\">Sends the current " +
    "timeline to the running After Effects as a comp (passes, " +
    "relight record, overlays, effects, lights, markers). " +
    "WIP: if AE is not open, a transfer script is written " +
    "for you to run by hand — it never claims sent without " +
    "AE confirming.</p>";
  groupBody("export", "Export").appendChild(sendAeWrap);
  $("rel-send-ae").addEventListener("click", sendTimelineToAe);

  // Send to Blender / Resolve (WIP) file-route buttons.
  const sendFileWrap = document.createElement("div");
  sendFileWrap.id = "rel-send-file-wrap";
  sendFileWrap.dataset.relStage = "export";
  sendFileWrap.dataset.relGroup = "Export";
  sendFileWrap.innerHTML =
    "<button type=\"button\" id=\"rel-send-blender\">" +
    "Send to Blender (WIP)</button> " +
    "<button type=\"button\" id=\"rel-send-resolve\">" +
    "Send to Resolve (WIP)</button>" +
    "<p class=\"hint\" id=\"rel-send-file-status\" " +
    "role=\"status\" aria-live=\"polite\">Writes " +
    "amvfx_timeline.json into the job folder for the Blender " +
    "add-on Timeline Stacks (VSE/compositor) or the Resolve " +
    "script (--timeline-json, --fusion). WIP file hand-off: " +
    "nothing is sent to the host; instructions and written " +
    "paths are shown here.</p>";
  groupBody("export", "Export").appendChild(sendFileWrap);
  $("rel-send-blender").addEventListener("click", () =>
    sendTimelineToFileHost("blender", "Blender"));
  $("rel-send-resolve").addEventListener("click", () =>
    sendTimelineToFileHost("resolve", "Resolve"));

  // Remaining panel children (slider blocks, extra-tools host)
  // stage for distribution; job label/row stay above the grid.
  [...panel.children].forEach((el) => {
    if (el === grid || el.querySelector &&
        el.querySelector("#rel-job")) return;
    if (el.getAttribute && el.getAttribute("for") === "rel-job")
      return;
    staging.appendChild(el);
  });
  for (const [stage, , ids] of RELIGHT_STAGES)
    ids.forEach((id) => tagRelightStage(id, stage));
  distributeRelightTools();

  // Timeline along the bottom (collapsible, ~200px).
  const timeline = document.createElement("section");
  timeline.id = "rel-timeline";
  timeline.className = "rel-timeline";
  timeline.setAttribute("aria-label", "Relight timeline");
  timeline.innerHTML =
    "<div class=\"tl-toolbar\">" +
    "<button type=\"button\" id=\"rel-timeline-toggle\" " +
    "aria-expanded=\"true\">Timeline</button>" +
    "<span id=\"rel-timeline-frame\" class=\"hint\"></span>" +
    "<span class=\"tl-zoom-controls\" role=\"group\" " +
    "aria-label=\"Timeline zoom\">" +
    "<button type=\"button\" id=\"rel-tl-zoom-out\" " +
    "title=\"Zoom timeline out\" aria-label=\"Zoom timeline out\">" +
    "−</button>" +
    "<input type=\"range\" id=\"rel-tl-zoom\" min=\"1\" " +
    "max=\"12\" step=\"0.5\" value=\"1\" " +
    "aria-label=\"Timeline zoom (1 is fit)\">" +
    "<button type=\"button\" id=\"rel-tl-zoom-in\" " +
    "title=\"Zoom timeline in\" aria-label=\"Zoom timeline in\">" +
    "+</button>" +
    "<button type=\"button\" id=\"rel-tl-zoom-fit\">Fit</button>" +
    "<span id=\"rel-tl-zoom-value\" class=\"hint\">Fit</span>" +
    "</span>" +
    "<button type=\"button\" id=\"rel-tl-split\" " +
    "title=\"Split selected layer at playhead " +
    "(Ctrl+Shift+D)\">Split</button>" +
    "<button type=\"button\" id=\"rel-tl-duplicate\">" +
    "Duplicate</button>" +
    "<button type=\"button\" id=\"rel-tl-delete\">Delete</button>" +
    "<button type=\"button\" id=\"rel-tl-up\" " +
    "title=\"Move layer up the stack\">Up</button>" +
    "<button type=\"button\" id=\"rel-tl-down\" " +
    "title=\"Move layer down the stack\">Down</button>" +
    "<input id=\"rel-tl-marker-name\" " +
    "aria-label=\"Marker name\" placeholder=\"Marker name…\">" +
    "<button type=\"button\" id=\"rel-tl-marker-add\" " +
    "title=\"Add a marker at the playhead\">Add marker</button>" +
    "<button type=\"button\" id=\"rel-tl-marker-prev\" " +
    "title=\"Previous marker\" " +
    "aria-label=\"Previous marker\">|◀</button>" +
    "<button type=\"button\" id=\"rel-tl-marker-next\" " +
    "title=\"Next marker\" " +
    "aria-label=\"Next marker\">▶|</button>" +
    "<input id=\"rel-timeline-name\" " +
    "aria-label=\"Timeline name\" placeholder=\"Timeline name…\">" +
    "<button type=\"button\" id=\"rel-tl-save-library\">" +
    "Save to Library</button>" +
    "<button type=\"button\" id=\"rel-tl-render\" " +
    "class=\"primary\">Render timeline</button>" +
    "<button type=\"button\" id=\"rel-tl-queue-render\" " +
    "title=\"Queue this timeline render (snapshot) in the " +
    "render queue on Home\">Queue render</button>" +
    "</div>" +
    "<div id=\"rel-timeline-body\">" +
    "<div class=\"tl-scroll\">" +
    "<div class=\"tl-zoom\" id=\"rel-timeline-zoom\">" +
    "<div class=\"tl-ruler-row\"><div class=\"tl-head-spacer\">" +
    "</div><div id=\"rel-timeline-ruler\" " +
    "title=\"Click to seek (Ctrl+wheel zooms)\"></div></div>" +
    "<div class=\"tl-audio-row\"><div class=\"tl-head tl-audio-head\">" +
    "<span class=\"tl-audio-label\">Audio</span>" +
    "<span class=\"hint tl-audio-note\" " +
    "id=\"rel-timeline-audio-note\"></span></div>" +
    "<canvas id=\"rel-timeline-waveform\" width=\"1200\" " +
    "height=\"44\" role=\"img\" aria-label=\"Timeline audio " +
    "waveform — click to seek\" title=\"Audio waveform " +
    "(sync reference; timeline renders are silent PNG " +
    "sequences) — click to seek\"></canvas></div>" +
    "<div id=\"rel-timeline-tracks\"></div>" +
    "<div id=\"rel-timeline-playhead\"></div></div></div>" +
    "<div id=\"rel-timeline-markers\" " +
    "class=\"tl-markers\"></div>" +
    "<div id=\"rel-timeline-inspector\" class=\"row\"></div>" +
    "<div class=\"tl-library\"><b>Library</b> " +
    "<span id=\"rel-timeline-library\"></span></div>" +
    "<p class=\"hint\" id=\"rel-timeline-status\" role=\"status\" " +
    "aria-live=\"polite\"></p></div>";
  const tlHost = $("tl-editor-host");
  if (tlHost) tlHost.appendChild(timeline);
  else grid.after(timeline);
  const mini = document.createElement("div");
  mini.className = "rel-mini-strip";
  mini.innerHTML =
    "<b>Light keyframes</b><span class=\"hint\">Start / mid / end " +
    "light animation edits above; layers, split, trim, blend " +
    "and markers live in the Timeline workspace.</span>" +
    "<button type=\"button\" data-goto=\"timeline\">" +
    "Open Timeline</button>";
  const rigChain = document.createElement("section");
  rigChain.id = "rel-rig-chain";
  rigChain.className = "rel-rig-chain";
  rigChain.setAttribute("aria-label", "Light rig chain");
  grid.after(rigChain);
  rigChain.after(mini);
  mini.querySelector("[data-goto]").addEventListener("click",
    () => goto("timeline"));
  $("rel-timeline-toggle").addEventListener("click", (e) => {
    const collapsed = timeline.classList.toggle("collapsed");
    e.target.setAttribute("aria-expanded", String(!collapsed));
  });
  const tlWave = $("rel-timeline-waveform");
  if (tlWave) tlWave.addEventListener("click", (e) => {
    if (!relTimeline) return;
    const rect = tlWave.getBoundingClientRect();
    if (!rect.width) return;
    const frac = Math.min(1, Math.max(0,
      (e.clientX - rect.left) / rect.width));
    seekRelPlayer(Math.round(frac *
      Math.max(1, relTimeline.frames || 1)));
  });
  $("rel-tl-split").addEventListener("click",
    splitTimelineLayer);
  $("rel-tl-duplicate").addEventListener("click",
    duplicateTimelineLayer);
  $("rel-tl-delete").addEventListener("click",
    deleteTimelineLayer);
  $("rel-tl-up").addEventListener("click", () =>
    moveTimelineLayer(1));
  $("rel-tl-down").addEventListener("click", () =>
    moveTimelineLayer(-1));
  $("rel-tl-marker-add").addEventListener("click",
    addTimelineMarker);
  $("rel-tl-marker-prev").addEventListener("click", () =>
    gotoTimelineMarker(-1));
  $("rel-tl-marker-next").addEventListener("click", () =>
    gotoTimelineMarker(1));
  $("rel-tl-save-library").addEventListener("click",
    saveTimelineToLibrary);
  $("rel-tl-render").addEventListener("click", renderTimelineJob);
  $("rel-tl-queue-render").addEventListener("click",
    queueTimelineRender);
  $("rel-tl-zoom-in").addEventListener("click", () =>
    setTimelineZoom(relTimelineZoom * 1.5));
  $("rel-tl-zoom-out").addEventListener("click", () =>
    setTimelineZoom(relTimelineZoom / 1.5));
  $("rel-tl-zoom-fit").addEventListener("click", () =>
    setTimelineZoom(1));
  $("rel-tl-zoom").addEventListener("input", (e) =>
    setTimelineZoom(Number(e.target.value)));
  timeline.querySelector(".tl-scroll")
    .addEventListener("wheel", (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      setTimelineZoom(relTimelineZoom *
        (e.deltaY < 0 ? 1.25 : 0.8));
    }, { passive: false });
  $("rel-timeline-ruler").addEventListener("pointerdown", (e) => {
    if (!relTimeline) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const frac = Math.min(1, Math.max(0,
      (e.clientX - rect.left) / (rect.width || 1)));
    seekRelPlayer(Math.round(frac * (relTimeline.frames - 1)));
  });
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey && e.shiftKey &&
          (e.key === "D" || e.key === "d"))) return;
    if (/INPUT|TEXTAREA|SELECT/.test(
        (e.target && e.target.tagName) || "")) return;
    const active = document.querySelector(".section.active");
    if (!active || (active.id !== "section-relight" &&
        active.id !== "section-timeline")) return;
    e.preventDefault();
    splitTimelineLayer();
  });
  // Playhead follows the player frame (sequence + video).
  const playerOnFrame = relPlayer.onFrame;
  relPlayer.onFrame = (frame) => {
    playerOnFrame(frame);
    syncTimelinePlayhead(frame, true);
  };
  // Key sliders keep the rig list/editor in sync.
  for (const id of ["rel-az", "rel-el", "rel-int", "rel-color"])
    $(id).addEventListener("input", () => {
      const key = ensureRelightLights()
        .find((l) => l.name === "key");
      if (!key) return;
      key.azimuth = Number($("rel-az").value);
      key.elevation = Number($("rel-el").value);
      key.intensity = Number($("rel-int").value);
      key.color = $("rel-color").value;
      renderLightList();
    });
  tools.addEventListener("input", refreshDirtyBadges);
  tools.addEventListener("change", refreshDirtyBadges);

  selectRelightStage("lights");
  renderLookCards(true);
  renderLightList();
  renderOverlayList();
  renderTimeline();
  refreshTimelineLibrary();
  applyPassBadges();
  refreshDirtyBadges();
}

function drawRelightScopes(img) {
  const canvas = $("rel-scopes");
  if (!canvas || !img || !img.naturalWidth) return;
  const ctx = canvas.getContext("2d");
  const tmp = document.createElement("canvas");
  tmp.width = 160; tmp.height = 90;
  const tctx = tmp.getContext("2d");
  try { tctx.drawImage(img, 0, 0, 160, 90); } catch (e) { return; }
  let data;
  try { data = tctx.getImageData(0, 0, 160, 90).data; }
  catch (e) { return; }
  const hist = [new Array(64).fill(0), new Array(64).fill(0),
                new Array(64).fill(0)];
  let sampled = 0, shadowClip = 0, highlightClip = 0;
  for (let i = 0; i < data.length; i += 16) {
    sampled++;
    let lo = false, hi = false;
    for (let c = 0; c < 3; c++) {
      hist[c][data[i + c] >> 2]++;
      if (data[i + c] <= 1) lo = true;
      if (data[i + c] >= 254) hi = true;
    }
    if (lo) shadowClip++;
    if (hi) highlightClip++;
  }
  ctx.fillStyle = "#000"; ctx.fillRect(0, 0, 480, 90);
  const scopeModeEl = $("rel-scope-mode");
  if (scopeModeEl && scopeModeEl.value === "waveform") {
    // Shared scope dock, waveform deck: per-column luma span
    // from the same sampled frame the histogram reads.
    ctx.fillStyle = "rgba(120,255,170,.75)";
    for (let x = 0; x < 160; x++) {
      let lo = 255, hi = 0;
      for (let y = 0; y < 90; y++) {
        const i = (y * 160 + x) * 4;
        const luma = 0.2126 * data[i] + 0.7152 * data[i + 1] +
          0.0722 * data[i + 2];
        if (luma < lo) lo = luma;
        if (luma > hi) hi = luma;
      }
      const top = 79 - hi / 255 * 76;
      ctx.fillRect(x * 3, top, 2,
        Math.max(1, (hi - lo) / 255 * 76));
    }
    drawScopeGraticule(ctx, 480, 90, "waveform");
    return;
  }
  const colours = ["rgba(255,80,80,.8)", "rgba(80,255,120,.8)",
                   "rgba(90,140,255,.8)"];
  const max = Math.max(...hist.flat(), 1);
  hist.forEach((h, c) => {
    ctx.fillStyle = colours[c];
    h.forEach((v, x) => {
      const bh = v / max * 76;
      ctx.fillRect(x * 7.5, 79 - bh, 6, bh);
    });
  });
  drawScopeGraticule(ctx, 480, 90, "histogram");
  // Clipping indicators (bundle 15), same thresholds as CC.
  const pct = (n) => sampled
    ? Math.round(1000 * n / sampled) / 10 : 0;
  if (shadowClip || highlightClip) {
    ctx.fillStyle = "#ff4455";
    if (shadowClip) ctx.fillRect(0, 0, 3, 10);
    if (highlightClip) ctx.fillRect(477, 0, 3, 10);
    ctx.font = "9px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(`clip shadows ${pct(shadowClip)}% · ` +
      `highlights ${pct(highlightClip)}%`, 474, 10);
  }
}
buildMblLayout();
// Pass-tool picker: a failed startup load used to leave an empty
// select forever (Apply then sent op:""). Repopulate on failure
// retries and on every status refresh, keeping the selection.
let passToolsLoading = false;
async function loadPassTools() {
  const sel = $("gen-pass-tool");
  if (!sel || passToolsLoading) return;
  passToolsLoading = true;
  try {
    const r = await api("GET", "/api/pass-tools").catch(() => null);
    if (r && Array.isArray(r.tools) && r.tools.length) {
      const keep = sel.value;
      sel.innerHTML = r.tools.map((t) =>
        `<option value="${esc(t.id)}">${esc(t.label)}</option>`)
        .join("");
      if ([...sel.options].some((o) => o.value === keep))
        sel.value = keep;
    } else if (!sel.options.length || !sel.value) {
      sel.innerHTML = '<option value="">(pass tools unavailable' +
        " — will retry)</option>";
    }
  } finally { passToolsLoading = false; }
}
loadPassTools();
$("gen-pass-tool-run").addEventListener("click", async () => {
  const btn = $("gen-pass-tool-run");
  if (btn.disabled) return;
  const job = ($("rel-job").value || "").trim();
  const op = $("gen-pass-tool").value;
  const pass = $("gen-pass-tool-pass").value;
  if (!op) {
    $("gen-status").textContent =
      "Pick a pass tool first — the tool list has not loaded yet " +
      "(retrying now).";
    loadPassTools();
    return;
  }
  if (!job) { $("gen-status").textContent =
    "Pick a job folder in Relight first — pass tools run on its passes.";
    return; }
  btn.disabled = true;
  $("gen-status").textContent =
    `Applying pass tool ${op} to ${pass} in ${job}…`;
  try {
    const r = await api("POST", "/api/pass-tool",
      { job_dir: job, pass, op })
      .catch((e) => ({ error: e.message }));
    $("gen-status").textContent = r.error
      ? `Error applying ${op} to ${pass} in ${job}: ${r.error}`
      : `Pass tool ${r.op} on ${r.pass} in ${job}: ` +
        `${r.frames} frame(s) in ${r.out_dir}`;
  } finally { btn.disabled = false; }
});

// Extra relight tools (post chain + engine controls that had no
// desktop UI): registry-built sliders, all live-preview wired.
const RELIGHT_EXTRA_TOOLS = [{"key": "saturation", "label": "saturation", "def": 1.0, "min": 0, "max": 3}, {"key": "vibrance", "label": "vibrance", "def": 0.0, "min": -1, "max": 1}, {"key": "temperature", "label": "temperature", "def": 0.0, "min": -1, "max": 1}, {"key": "tint", "label": "tint", "def": 0.0, "min": -1, "max": 1}, {"key": "highlights", "label": "highlights", "def": 0.0, "min": -1, "max": 1}, {"key": "shadows_lift", "label": "shadows lift", "def": 0.0, "min": -1, "max": 1}, {"key": "whites", "label": "whites", "def": 0.0, "min": -1, "max": 1}, {"key": "blacks", "label": "blacks", "def": 0.0, "min": -1, "max": 1}, {"key": "gamma", "label": "gamma", "def": 1.0, "min": 0.2, "max": 3}, {"key": "lift", "label": "lift", "def": 0.0, "min": -0.5, "max": 0.5}, {"key": "gain", "label": "gain", "def": 1.0, "min": 0, "max": 3}, {"key": "hue_shift", "label": "hue shift", "def": 0.0, "min": -180, "max": 180}, {"key": "split_shadow_strength", "label": "split shadow strength", "def": 0.0, "min": 0, "max": 1}, {"key": "split_highlight_strength", "label": "split highlight strength", "def": 0.0, "min": 0, "max": 1}, {"key": "vignette_strength", "label": "vignette strength", "def": 0.0, "min": 0, "max": 1}, {"key": "vignette_size", "label": "vignette size", "def": 0.7, "min": 0.1, "max": 1.5}, {"key": "vignette_protect_subject", "label": "vignette protect subject", "def": 0.75, "min": 0, "max": 1}, {"key": "grain_amount", "label": "grain amount", "def": 0.0, "min": 0, "max": 1}, {"key": "sharpen", "label": "sharpen", "def": 0.0, "min": 0, "max": 2}, {"key": "blur_amount", "label": "blur amount", "def": 0.0, "min": 0, "max": 1}, {"key": "chromatic_aberration", "label": "chromatic aberration", "def": 0.0, "min": 0, "max": 1}, {"key": "halation", "label": "halation", "def": 0.0, "min": 0, "max": 1}, {"key": "diffusion", "label": "diffusion", "def": 0.0, "min": 0, "max": 1}, {"key": "depth_blur", "label": "depth blur", "def": 0.0, "min": 0, "max": 1}, {"key": "focal_depth", "label": "focal depth", "def": 0.7, "min": 0, "max": 1}, {"key": "light_wrap", "label": "light wrap", "def": 0.0, "min": 0, "max": 1}, {"key": "edge_glow", "label": "edge glow", "def": 0.0, "min": 0, "max": 2}, {"key": "outline_strength", "label": "outline strength", "def": 0.0, "min": 0, "max": 1}, {"key": "posterize_mix", "label": "posterize mix", "def": 0.0, "min": 0, "max": 1}, {"key": "duotone_strength", "label": "duotone strength", "def": 0.0, "min": 0, "max": 1}, {"key": "sepia", "label": "sepia", "def": 0.0, "min": 0, "max": 1}, {"key": "bleach_bypass", "label": "bleach bypass", "def": 0.0, "min": 0, "max": 1}, {"key": "clarity", "label": "clarity", "def": 0.0, "min": -1, "max": 1}, {"key": "dehaze", "label": "dehaze", "def": 0.0, "min": 0, "max": 1}, {"key": "teal_orange", "label": "teal orange", "def": 0.0, "min": 0, "max": 1}, {"key": "cross_process", "label": "cross process", "def": 0.0, "min": 0, "max": 1}, {"key": "exposure", "label": "Exposure", "def": 1, "min": 0, "max": 3}, {"key": "ambient_intensity", "label": "Ambient intensity", "def": 0.22, "min": 0, "max": 1}, {"key": "cel_softness", "label": "Cel softness", "def": 0.25, "min": 0, "max": 1}, {"key": "normal_strength", "label": "Normal strength", "def": 1, "min": 0, "max": 2}, {"key": "diffuse_mix", "label": "Diffuse mix (basecolor)", "def": 1, "min": 0, "max": 1}, {"key": "roughness_scale", "label": "Roughness scale", "def": 1, "min": 0, "max": 2}, {"key": "metallic_scale", "label": "Metallic scale", "def": 1, "min": 0, "max": 2}, {"key": "ao_strength", "label": "AO strength", "def": 0.85, "min": 0, "max": 1}, {"key": "rim_strength", "label": "Rim strength", "def": 0.35, "min": 0, "max": 2}, {"key": "rim_power", "label": "Rim power", "def": 3, "min": 0, "max": 8}, {"key": "depth_strength", "label": "Depth relief", "def": 1, "min": 0, "max": 2}, {"key": "depth_black", "label": "Depth black point", "def": 0, "min": 0, "max": 1}, {"key": "depth_white", "label": "Depth white point", "def": 1, "min": 0, "max": 1}, {"key": "depth_gamma", "label": "Depth gamma", "def": 1, "min": 0.2, "max": 3}, {"key": "fog_strength", "label": "Fog strength", "def": 0, "min": 0, "max": 1}, {"key": "lineart_preserve", "label": "Line-art preserve", "def": 0.8, "min": 0, "max": 1}, {"key": "glow_threshold", "label": "Glow threshold", "def": 0.6, "min": 0, "max": 1}, {"key": "fill_intensity", "label": "Fill intensity", "def": 0.55, "min": 0, "max": 3}, {"key": "rim_intensity", "label": "Rim light intensity", "def": 1.1, "min": 0, "max": 3}, {"key": "back_intensity", "label": "Back intensity", "def": 0.8, "min": 0, "max": 3}, {"key": "key_distance", "label": "Key distance", "def": 2.2, "min": 0.2, "max": 6}, {"key": "key_radius", "label": "Key falloff radius", "def": 2.5, "min": 0.2, "max": 6}, {"key": "key_wrap", "label": "Key wrap", "def": 0.35, "min": 0, "max": 1}, {"key": "ambient_color", "label": "Ambient colour", "def": "#8899bb", "color": true}, {"key": "fog_color", "label": "Fog colour", "def": "#1a2030", "color": true}, {"key": "fill_color", "label": "Fill colour", "def": "#a8c8ff", "color": true}, {"key": "rim_color", "label": "Rim colour", "def": "#ffffff", "color": true}, {"key": "back_color", "label": "Back colour", "def": "#ff88cc", "color": true}];
function syncExtraToolValue(key) {
  const el = $("rel-x-" + key), out = $("rel-x-" + key + "-value");
  if (el && out) out.textContent = String(Number(el.value));
}
function buildRelightExtraTools() {
  // Populate the host index.html already provides (guarded on
  // children): the old guard saw #rel-extra-tools existed and
  // returned, so no extra tool ever rendered.
  const host = $("rel-extra-tools");
  // dataset.built: studio distribution moves the labels out of
  // the host into tab groups, so children.length alone would
  // rebuild (and duplicate) every extra tool on preset apply.
  if (!host || host.dataset.built || host.children.length) return;
  host.dataset.built = "1";
  host.innerHTML = RELIGHT_EXTRA_TOOLS.map((t) => {
    const stage = RELIGHT_EXTRA_STAGES[t.key] || "post";
    return t.color
      ? `<label data-rel-stage="${stage}">${t.label} ` +
        `<input type="color" id="rel-x-${t.key}" ` +
        `value="${t.def}"></label>`
      : `<label data-rel-stage="${stage}">${t.label} ` +
        `<input type="range" id="rel-x-${t.key}" min="${t.min}" ` +
        `max="${t.max}" step="0.01" value="${t.def}"> ` +
        `<output class="slider-value" id="rel-x-${t.key}-value" ` +
        `for="rel-x-${t.key}">${t.def}</output></label>`;
  }).join("");
  host.querySelectorAll("input").forEach((el) =>
    el.addEventListener("input", () => {
      const key = el.id.slice("rel-x-".length);
      relightExtraDirty.add(key);
      syncCanonicalLightFromExtra(key, el);
      // Manually raising a light's intensity enables it; dropping
      // it to 0 disables it. Untouched defaults never do either.
      if (key === "back_intensity")
        relightBackEnabled = Number(el.value) > 0;
      if (key === "fill_intensity")
        relightFillEnabled = Number(el.value) > 0;
      if (key === "rim_intensity")
        relightRimEnabled = Number(el.value) > 0;
      syncExtraToolValue(key);
      refreshDirtyBadges();
      clearTimeout(liveTimer); liveTimer = setTimeout(liveRelight, 20);
    }));
  distributeRelightTools();
  applyPassBadges();
  if (typeof selectRelightStage === "function")
    selectRelightStage(currentRelightStage);
}
function extraRelightSettings(settings) {
  // Dirty fields only: sending every default overrode presets
  // (fill/rim/ambient/post) and back_intensity's 0.8 default
  // switched the back light on for every render.
  for (const t of RELIGHT_EXTRA_TOOLS) {
    if (!relightExtraDirty.has(t.key)) continue;
    const el = $("rel-x-" + t.key);
    if (!el) continue;
    const v = t.color ? el.value : Number(el.value);
    const nested = /^(fill|rim|back)_(intensity|color)$/.exec(t.key);
    if (nested) {
      const [, name, field] = nested;
      settings[name] = settings[name] || {};
      settings[name][field] = v;
    } else if (t.key.startsWith("key_")) {
      settings.key = settings.key || {};
      settings.key[t.key.slice(4)] = v;
    } else settings[t.key] = v;
  }
  if (settings.fill) settings.fill.enabled = relightFillEnabled;
  if (settings.rim) settings.rim.enabled = relightRimEnabled;
  if (settings.back) settings.back.enabled = relightBackEnabled;
  return settings;
}

buildRelightExtraTools();
let relLoadToken = 0;
async function loadRelightSequence() {
  const job = $("rel-job").value.trim();
  const token = ++relLoadToken;
  // The previous job's relit result and preset thumbnails belong to
  // that clip; leaving them up under a new job path invites applying
  // a preset previewed on one clip to another.
  $("rel-result").hidden = true;
  $("rel-result").removeAttribute("src");
  $("rel-previews").innerHTML = "";
  renderLookCards(true); // name cards immediately, thumbs replace
  lastLiveRelightError = "";
  if (!job) {
    relPlayer.clear();
    relightKnownPasses = null; applyPassBadges();
    relTimeline = null; renderTimeline();
    setLooksStatus("Pick a job folder — looks apply live here.");
    return;
  }
  let r;
  try {
    r = await api("GET",
      "/api/job-frames?job_dir=" + encodeURIComponent(job));
  } catch (e) {
    if (token !== relLoadToken) return;
    relPlayer.clear();
    $("rel-status").textContent =
      "Could not load that job folder: " + e.message;
    return;
  }
  if (token !== relLoadToken || $("rel-job").value.trim() !== job)
    return; // a newer pick won; never paint the older job
  relightKnownPasses = (r && Array.isArray(r.passes))
    ? r.passes : null;
  applyPassBadges();
  if (r && r.frames && r.frames.length) {
    await relPlayer.loadSequence(r.frames, r.fps);
    relPlayer.loadWaveform({ job_dir: job });
    loadTimelineWaveform(job);
    $("rel-status").textContent =
      `Loaded ${r.count || r.frames.length} frame(s) @ ${r.fps} fps` +
      (r.format ? ` (${r.format.toUpperCase()} sequence)` : "") +
      " — live relight previews the frame on screen.";
    liveRelight();
    if (typeof studioSyncJobFromRelight === "function")
      studioSyncJobFromRelight(job, r);
    onRelightJobLoaded(job, r);
  } else if (r && r.video) {
    // Video-mode job: no sequence on disk; play the per-pass movie.
    await relPlayer.loadVideo(r.video, r.fps);
    relPlayer.loadWaveform({ job_dir: job });
    loadTimelineWaveform(job);
    $("rel-status").textContent =
      `Loaded per-pass movie (${(r.format || "video").toUpperCase()}` +
      (r.count ? `, ${r.count} frame(s)` : "") + ` @ ${r.fps} fps).`;
    liveRelight();
    if (typeof studioSyncJobFromRelight === "function")
      studioSyncJobFromRelight(job, r);
    onRelightJobLoaded(job, r);
  } else {
    // Empty/missing/EXR-only: clear the previous clip instead of
    // leaving it playing under the new path, and name the fix.
    relPlayer.clear();
    // No fake 1-frame timeline: Send/Render/Save would happily
    // transfer a timeline for a folder with no job in it.
    relTimeline = null;
    renderTimeline();
    $("rel-status").textContent = (r && r.warning) ||
      (r && r.error) ||
      "No source frames or movie found in that folder — pick a " +
      "generated AMVFX job folder.";
  }
}
$("rel-job").addEventListener("change", loadRelightSequence);
$("rel-live").addEventListener("change", () => {
  if ($("rel-live").checked) liveRelight();
  else relPlayer.overlay.hidden = true; // never leave a stale relight up
});


// Probe the picked input with the same preflight Generate runs, so a
// missing/corrupt file, unwritable output or odd frame rate surfaces
// on pick -- not after clicking Generate -- and the preview player
// steps frames at the source's real fps instead of a guess.
let genProbeSeq = 0;
// Suggest Settings Apply: preflight returns a structured
// suggestion {speed_profile, reason, hold_ratio}; it is shown
// with an Apply button and NEVER auto-applied -- only the click
// sets the speed-profile control, saves, and re-probes.
let pendingSuggestion = null;
function clearSuggestion() {
  pendingSuggestion = null;
  const btn = $("gen-apply-suggestion");
  if (btn) btn.hidden = true;
}
function renderSuggestion(sug, path) {
  const btn = $("gen-apply-suggestion");
  if (!btn || !sug || !SPEED_PROFILES[sug.speed_profile] ||
      (sug.speed_profile === $("gen-speed-profile").value &&
       (sug.keep_blinks !== false) ===
         $("gen-keep-blinks").checked)) {
    clearSuggestion();
    return;
  }
  pendingSuggestion = { profile: sug.speed_profile,
    reason: sug.reason || "",
    keepBlinks: sug.keep_blinks !== false,
    holdRatio: Number(sug.hold_ratio) || 0, path };
  const label = sug.speed_profile[0].toUpperCase() +
    sug.speed_profile.slice(1);
  btn.textContent = `Apply suggested profile: ${label} ` +
    `(${Math.round(pendingSuggestion.holdRatio * 100)}% ` +
    "held frames" +
    (pendingSuggestion.keepBlinks !==
       $("gen-keep-blinks").checked
      ? `, keep-blinks ${pendingSuggestion.keepBlinks
          ? "on" : "off"}` : "") + ")";
  btn.hidden = false;
}
$("gen-apply-suggestion").addEventListener("click", async () => {
  if (!pendingSuggestion) return;
  const { profile, path, keepBlinks } = pendingSuggestion;
  if ($("gen-input").value.trim() !== path) {
    clearSuggestion();  // suggestion belonged to the old clip
    return;
  }
  $("gen-speed-profile").value = profile;
  $("gen-keep-blinks").checked = keepBlinks !== false;
  syncAlphaQualityCheckbox();
  renderEffectiveSettings();
  clearSuggestion();
  try {
    await saveSettings(generateSettingsPatch());
  } catch (e) {
    $("gen-status").textContent =
      "Applied suggested profile " + profile +
      " but could not save it: " + e.message;
    return;
  }
  if ($("gen-input").value.trim() !== path) return;
  $("gen-status").textContent =
    "Applied suggested profile " + profile + " — re-checking…";
  probeGenerateInput(path, "");
});
async function probeGenerateInput(path, note) {
  const seq = ++genProbeSeq;
  // The status line claims readiness for the request Generate will
  // run, so validate with the same rules as the Run handler first:
  // bare Number("") === 0 probed a cleared trim/max-width as
  // "whole clip / source width" and painted "preflight OK" for a
  // request Generate itself refuses; CRF/Export FPS likewise.
  const range = readGenerateRange();
  const crfRaw = $("gen-crf").value, fpsRaw = $("gen-fps").value;
  let formatInvalid = "";
  try { collectOutputOptions("gen"); }
  catch (e) { formatInvalid = e.message; }
  const invalid = range.error || formatInvalid ||
    (!isWholeCrf(crfRaw)
      ? "Quality (CRF) must be a whole number 0-51 — fix it " +
        "before generating."
      : (fpsRaw === "" ||
         !(Number(fpsRaw) >= 0 && Number(fpsRaw) <= 240))
        ? "Export FPS must be 0-240 (0 = source fps) — fix it " +
          "before generating."
        : "");
  if (invalid) {
    clearSuggestion();
    if (!$("gen-run").disabled &&
        $("gen-input").value.trim() === path)
      renderPreflightChecklist({ phase: "invalid",
        message: invalid, passes: effectivePasses(),
        profile: $("gen-profile").value });
    if (!$("gen-run").disabled &&
        $("gen-input").value.trim() === path)
      $("gen-status").textContent =
        "Previewing " + path.split(/[\\/]/).pop() +
        " — preflight: " + invalid + (note || "");
    return;
  }
  let r;
  try {
    r = await api("POST", "/api/preflight", {
      input: path, profile: $("gen-profile").value,
      ...(genPassSelection
        ? { passes: [...genPassSelection] } : {}),
      device: $("gen-device").value,
      onnx_provider: $("gen-onnx-provider").value,
      onnx_fp16: $("gen-onnx-fp16").checked,
      // Speed fields identical to the Generate payload: omitting
      // them probed balanced/512 whatever was dialled in, so
      // Suggested/preflight/estimates described another job.
      alpha_quality: $("gen-alpha-quality").checked,
      speed_profile: $("gen-speed-profile").value,
      alpha_size: Number($("gen-alpha-size").value),
      depth_size: Number($("gen-depth-size").value),
      depth_polarity: $("gen-depth-polarity").value,
      alpha_source: $("gen-alpha-source").value,
      marigold_steps: Number($("gen-marigold-steps").value),
      encode_preset: $("gen-encode-preset").value,
      keep_blinks: $("gen-keep-blinks").checked,
      settings_in_output_name:
        $("gen-settings-in-output-name").checked,
      output_mode: $("gen-output-mode").value,
      output_options: collectOutputOptions("gen"),
      exr_companion: $("gen-exr-companion").checked,
      image_format: $("gen-imgfmt").value,
      video_container: $("gen-container").value,
      video_codec: $("gen-codec").value,
      start_frame: range.start,
      end_frame: range.end,
      max_width: range.maxWidth,
      collision_policy: $("gen-collision").value });
  } catch (e) {
    // Preview already shown; Generate re-checks. The checklist
    // must not keep the previous clip's green ticks though.
    if (seq === genProbeSeq &&
        $("gen-input").value.trim() === path &&
        !$("gen-run").disabled)
      renderPreflightChecklist({ phase: "unavailable",
        message: e.message, passes: effectivePasses(),
        profile: $("gen-profile").value });
    return;
  }
  if (seq !== genProbeSeq || $("gen-input").value.trim() !== path)
    return;  // a newer pick won; never paint the old probe
  const info = (r && r.info) || {};
  // Engine truth overwrites the client-mirror Will run line.
  const effSettings = info.effective_settings ||
    (r && r.effective_settings);
  if (effSettings) renderEffectiveSettings(effSettings);
  if (genPlayer.mode === "video" && info.fps) {
    genPlayer.fps = info.fps;
    genPlayer.fpsKnown = !info.fps_fallback;
    genPlayer.syncVideo();
  }
  if ($("gen-run").disabled) return;  // a generate owns the status line
  const name = path.split(/[\\/]/).pop();
  if (r && r.error) {
    clearSuggestion();
    renderPreflightChecklist({ phase: "error",
      message: r.error, passes: effectivePasses(),
      profile: $("gen-profile").value });
    // A refused probe (e.g. invalid trim) must not paint
    // "preflight OK" over a request Generate would reject.
    $("gen-status").textContent =
      "Previewing " + name + " — preflight: " + r.error + note;
    return;
  }
  if (r && r.errors && r.errors.length) {
    clearSuggestion();
    renderPreflightChecklist({ phase: "ok", report: r,
      name, passes: effectivePasses(),
      profile: $("gen-profile").value,
      outputMode: $("gen-output-mode").value,
      speedProfile: $("gen-speed-profile").value });
    $("gen-status").textContent =
      "Previewing " + name + " — preflight: " + r.errors.join("; ") +
      note;
    return;
  }
  const bits = [];
  if (info.resolution)
    bits.push(info.resolution[0] + "x" + info.resolution[1]);
  if (info.kind === "video" && info.fps)
    bits.push((Math.round(info.fps * 100) / 100) + " fps" +
              (info.fps_fallback ? " (container rate implausible)" : ""));
  if (info.source_frames && info.kind === "video")
    bits.push(info.source_frames + " frames");
  if (info.frames_estimate && info.source_frames &&
      info.frames_estimate !== info.source_frames)
    bits.push("trimmed to " + info.frames_estimate + " frames");
  if (info.output_resolution && info.resolution &&
      info.output_resolution.join("x") !== info.resolution.join("x"))
    bits.push("output " + info.output_resolution.join("x"));
  const preview = info.output_preview || {};
  if (preview.output_dir)
    bits.push("output -> " + preview.output_dir);
  const warn = (r && r.warnings && r.warnings.length)
    ? " Warning: " + r.warnings.join("; ") : "";
  const sug = info.suggestion || (r && r.suggestion);
  genTimeEstimates = info.time_estimates || null;
  renderSpeedCompare();
  renderPreflightChecklist({ phase: "ok", report: r,
    name, passes: effectivePasses(),
    profile: $("gen-profile").value,
    outputMode: $("gen-output-mode").value,
    speedProfile: $("gen-speed-profile").value });
  renderSuggestion(sug, path);
  const sugTxt = sug
    ? " Suggested: " + sug.speed_profile + " (" + sug.reason + ")" +
      (sug.speed_profile === $("gen-speed-profile").value &&
         (sug.keep_blinks !== false) ===
           $("gen-keep-blinks").checked
        ? " — already selected."
        : " — Apply button below, nothing changed yet.")
    : "";
  $("gen-status").textContent =
    "Previewing " + name +
    (bits.length ? " (" + bits.join(" · ") + ")" : "") +
    " — preflight OK." + sugTxt + warn + note;
}

// generate: preview chosen clip immediately (browse, type, or drop)
let genPreviewPath = null;
function previewChosenClip(path) {
  clearSuggestion();
  path = (path || "").trim();
  const cleared = invalidateGenerateResult(path);
  let note = cleared
    ? " Previous job previews cleared — they were for the old input."
    : "";
  // Trim belongs to the clip it was dialled for: carrying frame
  // numbers onto a different clip would silently cut it (or trim
  // past its end). Reset on a real input change and say so.
  if (path && genPreviewPath && path !== genPreviewPath &&
      (Number($("gen-start").value) || Number($("gen-end").value))) {
    $("gen-start").value = 0;
    $("gen-end").value = 0;
    note += " Trim reset — it was set for the previous clip.";
  }
  if (!path) {
    ++genProbeSeq;
    genPreviewPath = null;
    genTimeEstimates = null;
    renderSpeedCompare();
    renderPreflightChecklist({ phase: "empty",
      passes: effectivePasses(),
      profile: $("gen-profile").value });
    genPlayer.clear();
    if (!$("gen-run").disabled)
      $("gen-status").textContent =
        "Pick a clip to preview it here." + note;
    return;
  }
  if (/\.(mp4|mov|mkv|webm|m4v|avi)$/i.test(path)) {
    genPreviewPath = path;
    genPlayer.loadVideo(path);
    genPlayer.loadWaveform({ path });
    if (!$("gen-run").disabled)
      $("gen-status").textContent =
        "Previewing " + path.split(/[\\/]/).pop() + "." + note;
    probeGenerateInput(path, note);
  } else if (/\.(png|jpe?g|gif|webp|bmp|tiff?)$/i.test(path)) {
    genPreviewPath = path;
    genPlayer.clearWaveform();
    genPlayer.loadSequence([path], 24);
    if (!$("gen-run").disabled)
      $("gen-status").textContent =
        "Previewing " + path.split(/[\\/]/).pop() + "." + note;
    probeGenerateInput(path, note);
  } else {
    // Never leave the previous clip playing under an input it is
    // not: clear it and name what Generate accepts.
    ++genProbeSeq;
    genPreviewPath = null;
    genTimeEstimates = null;
    renderSpeedCompare();
    renderPreflightChecklist({ phase: "invalid",
      message: "unsupported file type — pick a video " +
        "(MP4/MOV/MKV/WebM/M4V/AVI) or a still image " +
        "(PNG/JPEG/GIF/WebP/BMP/TIFF)",
      passes: effectivePasses(),
      profile: $("gen-profile").value });
    genPlayer.clear();
    if (!$("gen-run").disabled) $("gen-status").textContent =
      "Cannot preview " + path.split(/[\\/]/).pop() +
      " — unsupported file type. Pick a video " +
      "(MP4/MOV/MKV/WebM/M4V/AVI) or a still image " +
      "(PNG/JPEG/GIF/WebP/BMP/TIFF)." + note;
  }
}
$("gen-input").addEventListener("change", () =>
  previewChosenClip($("gen-input").value));
let genInputTimer = null;
$("gen-input").addEventListener("input", () => {
  clearTimeout(genInputTimer);
  genInputTimer = setTimeout(() =>
    previewChosenClip($("gen-input").value), 600);
});
// The probe used to run only on pick: changing trim, max width,
// profile/device or any Output Module control afterwards left the
// old "preflight OK" (old trimmed estimate, old output folder) on
// screen for a request Generate would run differently. Re-probe
// the previewed input (debounced) whenever a control that feeds
// the request changes; numeric fields also on input so a cleared
// box is flagged as it is typed, not on blur.
let genReprobeTimer = null;
function scheduleGenerateReprobe() {
  if (!genPreviewPath || $("gen-run").disabled) return;
  markPreflightStale();
  clearTimeout(genReprobeTimer);
  genReprobeTimer = setTimeout(() => {
    if (genPreviewPath && !$("gen-run").disabled &&
        $("gen-input").value.trim() === genPreviewPath)
      probeGenerateInput(genPreviewPath, "");
  }, 400);
}
["gen-profile", "gen-device", "gen-onnx-provider", "gen-onnx-fp16",
 "gen-output-mode", "gen-exr-companion",
 "gen-imgfmt", "gen-container", "gen-codec", "gen-crf", "gen-fps",
 "gen-max-width", "gen-collision", "gen-start", "gen-end",
 // Speed controls feed the probe payload too: without these,
 // changing profile/alpha/depth/steps/encode left Suggested and
 // the preflight estimate describing the previous settings.
 "gen-alpha-quality", "gen-speed-profile", "gen-alpha-size",
 "gen-depth-size", "gen-depth-polarity", "gen-alpha-source",
 "gen-marigold-steps", "gen-encode-preset"]
  .forEach((id) => {
    $(id).addEventListener("change", scheduleGenerateReprobe);
    $(id).addEventListener("input", scheduleGenerateReprobe);
  });
const genStage = $("gen-player");
genStage.addEventListener("dragover", (e) => e.preventDefault());
genStage.addEventListener("drop", (e) => {
  e.preventDefault();
  const file = e.dataTransfer.files && e.dataTransfer.files[0];
  const path = file && ((window.amvfx && window.amvfx.pathForFile &&
    window.amvfx.pathForFile(file)) || file.path || "");
  if (path) {
    $("gen-input").value = path;
    enforceFormatForInput();  // dropped still forces sequence/EXR
    previewChosenClip(path);
  }
  else if (file) $("gen-status").textContent =
    "Drop could not read that file's path — use Browse… instead.";
});
genPlayer.video.addEventListener("error", () => {
  // A late error from the previous clip must not overwrite the
  // status of the still/unsupported input now on screen.
  if (genPlayer.mode !== "video" || !genPreviewPath ||
      $("gen-input").value.trim() !== genPreviewPath) return;
  $("gen-status").textContent =
    "Preview could not play this file in-app (codec/container). " +
    "Generation still works; try MP4/H.264 for preview.";
});

// Player keyboard shortcuts: Space play/pause, arrows step a frame,
// Shift+arrows step 10, M mute, L loop, F fullscreen, Home/End ends.
// Ignored while typing in a field; applies to the visible section.
document.addEventListener("keydown", (e) => {
  const tag = (e.target && e.target.tagName) || "";
  if (/INPUT|TEXTAREA|SELECT/.test(tag) || e.metaKey || e.ctrlKey ||
      e.altKey || (e.target && e.target.isContentEditable)) return;
  // Holding a toggle key auto-repeats keydown (KeyboardEvent.repeat):
  // Space/M/L/F flip-flopped play/mute/loop/fullscreen for as long
  // as the key was down, landing on a random state. Arrows keep
  // repeating — that is frame scrubbing — toggles fire once.
  if (e.repeat && (e.code === "Space" || e.key === "Home" ||
      e.key === "End" || /^[mlf]$/i.test(e.key))) return;
  // Space on a focused button/link activates it natively; toggling
  // playback here too would double-fire (e.g. Play cancels itself).
  if (e.code === "Space" && (tag === "BUTTON" || tag === "A")) return;
  const active = document.querySelector(".section.active");
  // Color Correction transport (bundle 23): Space/arrows/Home/
  // End step the graded preview, except arrows inside the chain
  // (they select layers there) and Space on a button (native).
  if (active && active.id === "section-color" &&
      typeof ccStepFrame === "function") {
    const inChain = e.target.closest &&
      e.target.closest(".cc-chain, .cc-node-graph");
    const stepN = e.shiftKey ? 10 : 1;
    if (e.code === "Space") {
      e.preventDefault(); ccTogglePlayback();
    } else if (!inChain && e.key === "ArrowLeft") {
      e.preventDefault(); ccStepFrame(-stepN);
    } else if (!inChain && e.key === "ArrowRight") {
      e.preventDefault(); ccStepFrame(stepN);
    } else if (e.key === "Home") {
      e.preventDefault(); ccSetFrame(0);
    } else if (e.key === "End") {
      e.preventDefault();
      if (bundle23.ccInfo && bundle23.ccInfo.count)
        ccSetFrame(bundle23.ccInfo.count - 1);
    } else if (e.key === "l" || e.key === "L") {
      const loop = $("cc-loop");
      if (loop) loop.checked = !loop.checked;
    } else return;
    return;
  }
  const player = !active ? null
    : active.id === "section-generate" ? genPlayer
    : active.id === "section-relight" ? relPlayer : null;
  if (!player || player.mode === "none") return;
  const stepN = e.shiftKey ? 10 : 1;
  if (e.code === "Space") { e.preventDefault(); player.toggle(); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); player.step(-stepN); }
  else if (e.key === "ArrowRight") { e.preventDefault(); player.step(stepN); }
  else if (e.key === "Home") { e.preventDefault(); player.step(-1e9); }
  else if (e.key === "End") { e.preventDefault(); player.step(1e9); }
  else if (e.key === "m" || e.key === "M") player.toggleMute();
  else if (e.key === "l" || e.key === "L") player.toggleLoop();
  else if (e.key === "f" || e.key === "F") player.fullscreen();
});

// ---- model library ----
// One model job at a time, visibly: every action button disables while
// a download/remove/profile job runs (a second click used to hit the
// job guard and surface as an "already running" alert), and re-renders
// from the filter/refresh respect that. Discovery searches carry a
// sequence number so a slow older response can never overwrite newer
// results, and discovery cards stay truthful after install/remove.
let modelsBusy = false;
let discoverSeq = 0;
let discoverResults = [];
let discoverQuery = "";
function setModelsBusy(busy) {
  modelsBusy = busy;
  document.querySelectorAll(
    "[data-model],[data-prune-model],[data-remove-model]," +
    "[data-discover],[data-profile-install]")
    .forEach((b) => { b.disabled = busy; });
  for (const id of ["models-install-lite", "models-install-gpu",
                    "models-refresh"]) {
    const el = $(id); if (el) el.disabled = busy;
  }
}
async function runModelJob(kind, body, onDone) {
  if (modelsBusy) return;
  stashFocusKey($("model-list"), document.activeElement);
  stashFocusKey($("discover-list"), document.activeElement);
  setModelsBusy(true);
  let result = null;
  let succeeded = false;
  try {
    result = await runJob(kind, body, "models-progress");
    succeeded = true;
  } catch (e) { showToast(e.message, "error", {
    actionLabel: "View", onAction: () => goto("models") }); }
  finally {
    let refreshError = null;
    try { await refreshStatus(); }
    catch (e) { refreshError = e; }
    syncDiscoverInstalled();
    renderDiscover();
    setModelsBusy(false);
    restoreFocusKey($("model-list"), null);
    restoreFocusKey($("discover-list"), null);
    // onDone runs after the refresh (which repaints the status
    // line) and receives the job result, so a completion note
    // built from it is not overwritten by the refresh.
    if (succeeded && onDone) onDone(result);
    if (refreshError)
      // Silently keeping the last state after a successful install
      // left the model showing "not installed" with no explanation.
      noteModelsRefreshFailure(refreshError);
  }
}
function noteModelsRefreshFailure(e) {
  const el = $("models-status");
  const note = `Refresh failed: ${e.message} — showing last known ` +
    `state${lastStatusRefreshAt
      ? " from " + lastStatusRefreshAt : ""}.`;
  if (!el.textContent.includes("Refresh failed:"))
    el.textContent = el.textContent
      ? el.textContent + " · " + note : note;
}
function syncDiscoverInstalled() {
  const byRepo = new Map((state.models || []).map((m) => [m.repo, m]));
  for (const r of discoverResults)
    if (byRepo.has(r.repo)) r.installed = !!byRepo.get(r.repo).installed;
}
// ---- Models tab cards (bundle 11) ----
// Profile readiness as visual cards (bar counts whole models
// only), licence/commercial badges, labelled size/repo rows and
// quick-filter chips so 35 models are not one undifferentiated
// wall. Pure helpers node-tested.
let modelChip = "All";
let modelListLimit = 24;
let modelFilterKey = "";
const MODEL_CHIPS = ["All", "Installed", "Missing", "Partial",
  "Lite", "GPU", "Commercial OK", "Non-commercial", "Wired"];
function modelMatchesChip(m, chip) {
  switch (chip) {
    case "Installed": return !!m.installed;
    case "Missing": return m.state === "missing" || !m.state;
    case "Partial": return m.state === "partial";
    case "Lite": return m.profile === "lite";
    case "GPU": return m.profile === "gpu";
    case "Commercial OK": return m.commercial === "yes";
    case "Non-commercial":
      return m.commercial === "non-commercial";
    case "Wired": return !!m.wired;
    default: return true;
  }
}
function profileReadinessCard(key, profile, modelsById,
                               depsMissing) {
  profile = profile || {};
  const required = profile.required ||
    [...(profile.installed || []), ...(profile.missing || []),
     ...(profile.partial || [])];
  const total = profile.total || required.length;
  const installed = (profile.installed || []).length;
  const pct = total ? Math.round(100 * installed / total) : 0;
  const stateOf = (id) => (profile.partial || []).includes(id)
    ? "partial" : (profile.missing || []).includes(id)
      ? "missing" : "installed";
  return { key, label: key === "gpu" ? "GPU profile"
      : "Lite profile",
    ready: !!profile.ready, installed, total, pct,
    depsMissing: depsMissing || profile.deps_missing || [],
    models: required.map((id) => ({
      id, state: stateOf(id),
      name: (modelsById[id] || {}).name || id })) };
}
function renderModelProfiles() {
  const host = $("model-profiles");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  const profiles = state.model_profiles || {};
  const byId = Object.fromEntries(
    (state.models || []).map((m) => [m.id, m]));
  const cards = ["lite", "gpu"].filter((k) => profiles[k])
    .map((k) => profileReadinessCard(k, profiles[k], byId,
      k === "gpu" ? state.gpu_deps_missing : []));
  host.innerHTML = cards.map((c) =>
    `<div class="card profile-card"><div class="ext-head">` +
    `<h3>${esc(c.label)}</h3>` +
    `<span class="pill ${c.ready ? "on" : "warn"}">` +
    `${c.ready ? "ready" : "not ready"}</span></div>` +
    `<div class="readiness-bar" role="progressbar" ` +
    `aria-label="${esc(c.label)} readiness" aria-valuemin="0" ` +
    `aria-valuemax="${c.total}" aria-valuenow="${c.installed}">` +
    `<span style="width:${c.pct}%"></span></div>` +
    labelledRow("Models",
      `${c.installed}/${c.total} whole (${c.pct}%)`) +
    `<div class="badge-row">` + c.models.map((m) =>
      `<span class="badge ${m.state === "installed"
        ? "badge-ok" : m.state === "partial"
          ? "badge-warn" : "badge-bad"}" ` +
      `title="${esc(m.name)}: ${esc(m.state)}">` +
      `${m.state === "installed" ? "✓"
        : m.state === "partial" ? "◐" : "○"} ${esc(m.id)}` +
      `</span>`).join("") + `</div>` +
    (c.key === "gpu"
      ? labelledRow("GPU deps", c.depsMissing.length
          ? `missing: ${esc(c.depsMissing.join(", "))} — ` +
            "GPU generate installs them automatically"
          : "ready")
      : labelledRow("Runs on", "CPU (ONNX) — no GPU needed")) +
    `<div class="card-actions"><button` +
    `${modelsBusy ? " disabled" : ""} ` +
    `data-focus-key="profile:${esc(c.key)}" ` +
    `data-profile-install="${esc(c.key)}" ` +
    `aria-label="${c.ready ? "Verify" : "Install"} ` +
    `${esc(c.label)} models">` +
    `${c.ready ? "Verify models"
      : "Install " + esc(c.label) + " models"}</button></div>` +
    `</div>`).join("");
  host.querySelectorAll("[data-profile-install]").forEach((b) =>
    b.addEventListener("click", () =>
      runModelJob("install-profile",
        { profile: b.dataset.profileInstall })));
  restoreFocusKey(host, focusKey);
}
function renderModelChips() {
  const host = $("model-chips");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  const all = state.models || [];
  host.innerHTML = MODEL_CHIPS.map((chip) => {
    const count = chip === "All" ? all.length
      : all.filter((m) => modelMatchesChip(m, chip)).length;
    return `<button type="button" class="look-cat-chip` +
      `${chip === modelChip ? " on" : ""}" ` +
      `data-model-chip="${esc(chip)}" ` +
      `data-focus-key="model-chip:${esc(chip)}" ` +
      `aria-pressed="${chip === modelChip}">` +
      `${esc(chip)} (${count})</button>`;
  }).join("");
  host.querySelectorAll("[data-model-chip]").forEach((b) =>
    b.addEventListener("click", () => {
      modelChip = b.dataset.modelChip;
      renderModels();
    }));
  restoreFocusKey(host, focusKey);
}
function modelCardHtml(m, maxSize) {
  const action = m.state === "partial"
    ? "Repair (resume download)"
    : m.installed ? "Reinstall / verify" : "Install";
  const size = Number(m.size_bytes) || 0;
  const sizePct = size && maxSize
    ? Math.max(2, Math.round(100 * size / maxSize)) : 0;
  const stateLabel = m.state === "partial" ? "partial download"
    : m.installed
      ? (m.completeness_verified
          ? "installed · verified complete" : "installed")
      : "not installed";
  return `<div class="card model-card"><div class="ext-head">` +
    `<h3>${esc(m.name)}</h3>` +
    `<span class="pill ${m.installed ? "on"
      : m.state === "partial" ? "warn" : ""}">` +
    `${esc(stateLabel)}</span></div>` +
    `<div class="badge-row">` +
    `<span class="badge badge-pass">${esc(m.pass)}</span>` +
    `<span class="badge">${esc(m.profile)} profile</span>` +
    `<span class="badge">${esc(m.media)}</span>` +
    licenceBadgesHtml(m.license, m.commercial) +
    `<span class="badge ${m.wired ? "badge-ok" : ""}">` +
    `${m.wired ? "wired into passes"
      : "discoverable (not wired yet)"}</span></div>` +
    (m.notes ? `<p>${esc(m.notes)}</p>` : "") +
    labelledRow("Size on disk", size
      ? `${fmtBytes(size)}` +
        `<span class="size-bar" aria-hidden="true">` +
        `<span style="width:${sizePct}%"></span></span>`
      : "not downloaded — size is known once installed") +
    labelledRow("Repo", `<code>${esc(m.repo)}</code>`) +
    (m.detail ? labelledRow("State", esc(m.detail)) : "") +
    `<div class="card-actions">` +
    `<button${modelsBusy ? " disabled" : ""} ` +
    `data-focus-key="model:${esc(m.id)}" ` +
    `data-model="${esc(m.id)}" ` +
    `data-force="${m.installed ? "1" : ""}" ` +
    `aria-label="${action} ${esc(m.name)}">${action}</button>` +
    (m.stale_incomplete_bytes
      ? `<button${modelsBusy ? " disabled" : ""} ` +
        `data-focus-key="prune:${esc(m.id)}" ` +
        `data-prune-model="${esc(m.id)}" ` +
        `aria-label="Clean up stale partials for ${esc(m.name)}">` +
        `Clean up stale partials (` +
        `${fmtBytes(m.stale_incomplete_bytes)})</button>` : "") +
    (m.state && m.state !== "missing"
      ? `<button${modelsBusy ? " disabled" : ""} ` +
        `data-focus-key="remove:${esc(m.id)}" ` +
        `data-remove-model="${esc(m.id)}" ` +
        `data-name="${esc(m.name)}" ` +
        `data-state="${esc(m.state)}" ` +
        `data-size="${size}" ` +
        `data-linked="${esc(m.linked_target || "")}" ` +
        `aria-label="Remove ${esc(m.name)}">Remove</button>`
      : "") +
    `</div></div>`;
}

function renderModels() {
  const all = state.models || [];
  const q = (($("models-filter") || {}).value || "").toLowerCase();
  const filterKey = modelChip + "\n" + q;
  if (filterKey !== modelFilterKey) {
    modelFilterKey = filterKey;
    modelListLimit = 24;
  }
  const matchingModels = all.filter((m) =>
    modelMatchesChip(m, modelChip) && (!q ||
    (m.name + " " + m.pass + " " + m.repo + " " + m.license +
     " " + (m.commercial || "") + " " + m.profile)
      .toLowerCase().includes(q)));
  const models = matchingModels.slice(0, modelListLimit);
  const missingDeps = state.gpu_deps_missing || [];
  const profiles = state.model_profiles || {};
  const profileText = ["lite", "gpu"].filter((k) => profiles[k])
    .map((k) => `${k} profile ${profiles[k].ready ? "ready"
      : "not ready (" + [...(profiles[k].missing || []),
        ...(profiles[k].partial || []).map((id) => id + " partial")]
        .join(", ") + ")"}`).join(" · ");
  const fmtSize = (n) => !n ? "" : n >= 1073741824
    ? ` · ${(n / 1073741824).toFixed(2)} GB on disk`
    : ` · ${Math.max(1, Math.round(n / 1048576))} MB on disk`;
  $("models-status").textContent =
    `${all.filter((m) => m.installed).length}/${all.length} models installed` +
    (all.some((m) => m.state === "partial")
      ? ` · ${all.filter((m) => m.state === "partial").length} partial (Repair resumes)` : "") +
    (profileText ? ` · ${profileText}` : "") +
    ((q || modelChip !== "All")
      ? ` · showing ${matchingModels.length}` +
        (modelChip !== "All" ? ` ${modelChip}` : "") +
        (q ? ` matching "${q}"` : "") : "") +
    (missingDeps.length
      ? ` · GPU deps missing (${missingDeps.join(", ")}) — GPU generate installs them automatically`
      : " · GPU deps ready") +
    (lastStatusRefreshAt
      ? ` · refreshed ${lastStatusRefreshAt}` : "");
  renderModelProfiles();
  renderModelChips();
  const modelFocusKey = captureFocusKey($("model-list"));
  const maxSize = Math.max(0,
    ...all.map((m) => Number(m.size_bytes) || 0));
  $("model-list").innerHTML = models.length
    ? models.map((m) => modelCardHtml(m, maxSize)).join("")
    : "<div class='card empty-state'><p>No models match — " +
      "clear the filter or pick All.</p></div>";
  if (matchingModels.length > models.length) {
    const more = document.createElement("button");
    more.type = "button";
    more.className = "show-more";
    more.dataset.focusKey = "model-show-more";
    more.textContent = `Show all ${matchingModels.length} ` +
      `models (${matchingModels.length - models.length} more)`;
    more.addEventListener("click", () => {
      modelListLimit = matchingModels.length;
      renderModels();
    });
    $("model-list").appendChild(more);
  }
  document.querySelectorAll("[data-model]").forEach((b) =>
    b.addEventListener("click", () =>
      runModelJob("install-model",
                  { model: b.dataset.model, force: !!b.dataset.force })));
  document.querySelectorAll("[data-prune-model]").forEach((b) =>
    b.addEventListener("click", () =>
      runModelJob("prune-model-incomplete",
                  { model: b.dataset.pruneModel }, (result) => {
        if (!result) return;
        const freed = Number(result.freed_bytes) || 0;
        const size = freed >= 1073741824
          ? (freed / 1073741824).toFixed(2) + " GB"
          : Math.max(1, Math.round(freed / 1048576)) + " MB";
        const el = $("models-status");
        el.textContent += ` · Cleaned ${result.removed_files} stale ` +
          `partial(s), freed ${size}` +
          (result.failed_files
            ? `; ${result.failed_files} could not be removed ` +
              `(locked or read-only) — close anything using the ` +
              `model cache and try again`
            : "");
      })));
  document.querySelectorAll("[data-remove-model]").forEach((b) =>
    b.addEventListener("click", async () => {
      const what = b.dataset.state === "partial"
        ? "partial download" : "installed model";
      const size = fmtSize(Number(b.dataset.size) || 0);
      if (!confirm(`Remove ${b.dataset.name || b.dataset.removeModel} ` +
                   `(${what}${size}) from the local model cache? ` +
                   (b.dataset.linked
                     ? `Its folder is a link to ${b.dataset.linked}; ` +
                       "that linked folder and the link are deleted. "
                     : "") +
                   "Generate will re-download it if needed. Settings, " +
                   "presets and other models are untouched.")) return;
      const modelName = b.dataset.name || b.dataset.removeModel;
      await runModelJob("remove-model",
                        { model: b.dataset.removeModel }, (result) => {
        if (!result) return;
        const freed = Number(result.freed_bytes) || 0;
        const freedText = freed >= 1073741824
          ? (freed / 1073741824).toFixed(2) + " GB"
          : freed >= 1048576
            ? Math.round(freed / 1048576) + " MB"
            : freed + " bytes";
        const el = $("models-status");
        el.textContent += result.removed
          ? ` · Removed ${modelName}, freed ${freedText}` +
            (result.detail ? ` (${result.detail})` : "")
          : ` · ${modelName}: ${result.detail || "nothing to remove"}`;
      });
    }));
  restoreFocusKey($("model-list"), modelFocusKey);
}
$("models-refresh").addEventListener("click", async () => {
  // Bare refreshStatus as the handler meant: no busy guard (double
  // clicks raced), an unhandled rejection on engine error (the old
  // counts stayed up claiming to be current), and discovery cards
  // never re-synced, so an externally installed/removed model kept
  // its stale Install/Installed card after a manual refresh.
  if (modelsBusy) return;
  const btn = $("models-refresh");
  btn.disabled = true;
  btn.textContent = "Refreshing…";
  try {
    if (await refreshStatus()) {
      syncDiscoverInstalled();
      renderDiscover();
    }
  } catch (e) {
    noteModelsRefreshFailure(e);
  } finally {
    btn.disabled = modelsBusy;
    btn.textContent = "Refresh";
  }
});
$("models-filter").addEventListener("input", renderModels);
$("models-install-lite").addEventListener("click", () =>
  runModelJob("install-profile", { profile: "lite" }));
$("models-install-gpu").addEventListener("click", () =>
  runModelJob("install-profile", { profile: "gpu" }));
function discoverCardHtml(m) {
  return `<div class="card model-card discover-card">` +
    `<div class="ext-head"><h3>${esc(m.repo)}</h3>` +
    `<span class="pill ${m.installed ? "on" : ""}">` +
    `${m.installed ? "installed"
      : m.in_library ? "in library" : "discovered"}</span></div>` +
    `<div class="badge-row">` +
    licenceBadgesHtml(m.license, m.commercial) +
    (m.gated ? `<span class="badge badge-warn">gated</span>` : "") +
    (m.pipeline_tag
      ? `<span class="badge">${esc(m.pipeline_tag)}</span>` : "") +
    `</div>` +
    labelledRow("Downloads",
      (Number(m.downloads) || 0).toLocaleString()) +
    labelledRow("Likes", "♥ " + (Number(m.likes) || 0)) +
    labelledRow("Repo", `<code>${esc(m.repo)}</code>`) +
    `<div class="card-actions">` +
    (m.gated
      ? `<button disabled aria-label="Install ${esc(m.repo)} ` +
        `(gated — accept its licence on Hugging Face first)" ` +
        `title="Accept this model's licence on Hugging Face ` +
        `and sign in first">Gated — accept licence on HF ` +
        `first</button>`
      : m.installed
        ? `<button disabled aria-label="${esc(m.repo)} is ` +
          `installed">Installed</button>`
        : `<button${modelsBusy ? " disabled" : ""} ` +
          `data-focus-key="discover:${esc(m.repo)}" ` +
          `data-discover="${esc(m.repo)}" ` +
          `aria-label="Install ${esc(m.repo)}">Install</button>`) +
    `</div></div>`;
}
function renderDiscover() {
  const results = discoverResults;
  const head = discoverQuery
    ? `<div class="card"><p>${results.length} result(s) for ` +
      `"${esc(discoverQuery)}" on Hugging Face.</p></div>` : "";
  $("discover-list").innerHTML = head + (results.length
    ? results.map(discoverCardHtml).join("")
    : discoverQuery
      ? "<div class='card empty-state'><p>No models found — " +
        "try another search.</p></div>"
      : "");
  restoreFocusKey($("discover-list"),
    captureFocusKey($("discover-list")));
  document.querySelectorAll("[data-discover]").forEach((b) =>
    b.addEventListener("click", () =>
      runModelJob("install-model", { model: b.dataset.discover }, () => {
        const hit = discoverResults.find((r) => r.repo === b.dataset.discover);
        if (hit) hit.installed = true;
        // onDone runs after runModelJob's renderDiscover, and a
        // discovered (not-in-library) model is not in state.models
        // for syncDiscoverInstalled to flip: without this repaint
        // the card kept an enabled Install button after installing.
        renderDiscover();
      })));
}
async function runDiscover() {
  const q = $("discover-q").value.trim() || $("discover-pass").value;
  const seq = ++discoverSeq;
  $("discover-run").disabled = true;
  $("discover-list").innerHTML =
    `<div class="card"><p>Searching Hugging Face for "${esc(q)}"…</p></div>`;
  try {
    const r = await api("GET", "/api/models/discover?q=" +
      encodeURIComponent(q));
    if (seq !== discoverSeq) return;  // a newer search owns the list
    if (r.error) {
      discoverResults = []; discoverQuery = "";
      $("discover-list").innerHTML =
        `<div class="card"><p>Discovery failed for "${esc(q)}": ` +
        `${esc(r.error)}</p></div>`;
      return;
    }
    discoverResults = r.results || [];
    discoverQuery = q;
    renderDiscover();
  } catch (e) {
    if (seq !== discoverSeq) return;
    discoverResults = []; discoverQuery = "";
    $("discover-list").innerHTML =
      `<div class="card"><p>Discovery failed for "${esc(q)}": ` +
      `${esc(e.message)}</p></div>`;
  } finally {
    if (seq === discoverSeq) $("discover-run").disabled = false;
  }
}
$("discover-run").addEventListener("click", runDiscover);
$("discover-q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") runDiscover();
});


// ---- character stage & looks (WIP) ----
const LOOK_FIELDS = [["lift", -0.5, 0.5, 0], ["gamma", 0.2, 3, 1],
  ["gain", 0, 3, 1], ["contrast", 0, 3, 1], ["saturation", 0, 3, 1],
  ["temperature", -1, 1, 0], ["glow", 0, 1, 0],
  ["vignette", 0, 1, 0], ["rays", 0, 1, 0], ["grain", 0, 1, 0],
  ["halation", 0, 1, 0],
  ["aberration", 0, 1, 0], ["sharpen", 0, 1, 0],
  ["diffusion", 0, 1, 0], ["tiltshift", 0, 1, 0],
  ["streak", 0, 1, 0], ["halftone", 0, 1, 0],
  ["outline", 0, 1, 0], ["mosaic", 0, 1, 0],
  ["scanlines", 0, 1, 0], ["fisheye", 0, 1, 0],
  ["speedlines", 0, 1, 0], ["glitch", 0, 1, 0],
  ["ripple", 0, 1, 0], ["swirl", 0, 1, 0],
  ["kaleidoscope", 0, 1, 0], ["zoomblur", 0, 1, 0],
  ["spinblur", 0, 1, 0], ["motionblur", 0, 1, 0],
  ["echo", 0, 1, 0], ["lightleak", 0, 1, 0],
  ["letterbox", 0, 1, 0], ["reflect", 0, 1, 0],
  ["sparkle", 0, 1, 0], ["petals", 0, 1, 0],
  ["snow", 0, 1, 0], ["rain", 0, 1, 0], ["leaves", 0, 1, 0],
  ["fireflies", 0, 1, 0], ["bubbles", 0, 1, 0],
  ["confetti", 0, 1, 0], ["hearts", 0, 1, 0],
  ["stars", 0, 1, 0], ["butterflies", 0, 1, 0],
  ["feathers", 0, 1, 0], ["embers", 0, 1, 0],
  ["dust", 0, 1, 0], ["pollen", 0, 1, 0],
  ["mist", 0, 1, 0], ["aurora", 0, 1, 0],
  ["lanterns", 0, 1, 0], ["comets", 0, 1, 0],
  ["fireworks", 0, 1, 0], ["balloons", 0, 1, 0],
  ["kites", 0, 1, 0], ["pinwheels", 0, 1, 0],
  ["paperplanes", 0, 1, 0],
  ["dragonflies", 0, 1, 0], ["bees", 0, 1, 0],
  ["ladybugs", 0, 1, 0],
  ["acorns", 0, 1, 0],
  ["mushrooms", 0, 1, 0],
  ["pinecones", 0, 1, 0],
  ["seashells", 0, 1, 0],
  ["snowflakes", 0, 1, 0],
  ["icicles", 0, 1, 0],
  ["frost", 0, 1, 0],
  ["dew", 0, 1, 0],
  ["cobwebs", 0, 1, 0],
  ["moths", 0, 1, 0]];
// The 71 look sliders used to render as one always-expanded
// wall. They now build once into categorised collapsible groups
// (first open, changed-count badge per group, search filter);
// ids (look-<field> / look-<field>-v) and the single input
// listener per slider are unchanged.
const LOOK_GROUPS = [
  ["Colour", ["lift", "gamma", "gain", "contrast",
    "saturation", "temperature"]],
  ["Lens & Glow", ["glow", "vignette", "rays", "halation",
    "aberration", "sharpen", "diffusion", "tiltshift",
    "streak", "lightleak", "letterbox", "reflect",
    "zoomblur", "spinblur", "motionblur", "echo"]],
  ["Distortion", ["halftone", "outline", "mosaic",
    "scanlines", "fisheye", "speedlines", "glitch", "ripple",
    "swirl", "kaleidoscope"]],
  ["Particles", ["sparkle", "petals", "snow", "rain",
    "leaves", "fireflies", "bubbles", "confetti", "hearts",
    "stars", "butterflies", "feathers", "embers", "dust",
    "pollen", "lanterns", "comets", "fireworks", "balloons",
    "kites", "pinwheels", "paperplanes", "dragonflies",
    "bees", "ladybugs", "acorns", "mushrooms", "pinecones",
    "seashells", "snowflakes", "icicles", "frost", "dew",
    "cobwebs", "moths"]],
  ["Atmosphere", ["grain", "mist", "aurora"]],
];
function refreshLookBadges() {
  const defaults = Object.fromEntries(
    LOOK_FIELDS.map(([f, , , v]) => [f, v]));
  document.querySelectorAll(".look-group").forEach((group) => {
    let dirty = 0;
    group.querySelectorAll("[data-look-field]").forEach((label) => {
      const f = label.dataset.lookField;
      if (Number($("look-" + f).value) !== defaults[f]) dirty++;
    });
    const badge = group.querySelector(".look-badge");
    if (badge) {
      badge.hidden = !dirty;
      badge.textContent = dirty ? String(dirty) : "";
      badge.title = dirty
        ? `${dirty} changed slider(s) in this group` : "";
    }
  });
}
function applyLookSearch() {
  const input = $("look-search");
  const query = input ? input.value.trim().toLowerCase() : "";
  let anyHit = false;
  document.querySelectorAll(".look-group").forEach((group, i) => {
    let hit = false;
    group.querySelectorAll("[data-look-field]").forEach((label) => {
      label.hidden = !!query &&
        !label.dataset.lookField.includes(query);
      if (!label.hidden) hit = true;
    });
    group.hidden = !hit;
    if (hit) anyHit = true;
    // Search opens matching groups; clearing restores the
    // saved workspace layout (first group by default) instead
    // of a fully expanded wall.
    group.open = query ? hit
      : (typeof panelOpenSaved === "function"
         ? panelOpenSaved(group, i === 0) : i === 0);
  });
  const empty = $("look-search-empty");
  if (empty) empty.hidden = anyHit;
}
{
  const byField = Object.fromEntries(
    LOOK_FIELDS.map((entry) => [entry[0], entry]));
  const grouped = new Set(LOOK_GROUPS.flatMap(([, fs]) => fs));
  $("look-sliders").innerHTML = LOOK_GROUPS.map(
    ([name, fields], i) => {
      // Ungrouped fields land in the last group, never vanish.
      const all = i === LOOK_GROUPS.length - 1
        ? [...fields, ...LOOK_FIELDS.map(([f]) => f)
            .filter((f) => !grouped.has(f))]
        : fields;
      const sliders = all.map((f) => {
        const [, lo, hi, v] = byField[f];
        return `<label data-look-field="${f}">` +
          `<span class="slider-head">${f} ` +
          `<span id="look-${f}-v" class="slider-value">${v}` +
          `</span></span>` +
          `<input type="range" id="look-${f}" min="${lo}" ` +
          `max="${hi}" step="0.01" value="${v}"></label>`;
      }).join("");
      return `<details class="look-group" ` +
        `data-look-group="${esc(name)}"` +
        (i === 0 ? " open" : "") +
        `><summary>${esc(name)} ` +
        '<span class="dirty-badge look-badge" hidden></span>' +
        `</summary><div class="look-group-body sliders">` +
        sliders + "</div></details>";
    }).join("");
}
LOOK_FIELDS.forEach(([f]) => $("look-" + f).addEventListener("input",
  (e) => {
    $("look-" + f + "-v").textContent = e.target.value;
    refreshLookBadges();
  }));
if ($("look-search"))
  $("look-search").addEventListener("input", applyLookSearch);
refreshLookBadges();
function setLookSliders(look) {
  LOOK_FIELDS.forEach(([f]) => {
    if (look[f] === undefined) return;
    $("look-" + f).value = look[f];
    $("look-" + f + "-v").textContent = look[f];
  });
  refreshLookBadges();
}
// Sequenced: overlapping refreshes (init, after save/import/delete)
// raced with no guard, so a slower older reply could resurrect a
// deleted look in the Stage picker and in customLookNames (which
// drives the overwrite confirmation).  Failure returns false so the
// caller can say the picker is stale instead of claiming success
// over an out-of-date list.  selectName, when given, becomes the
// Stage selection (a just-saved/imported look is ready to composite
// with); otherwise the current selection is kept if it still exists.
let lookOptionsSeq = 0;
async function refreshLookOptions(selectName) {
  const seq = ++lookOptionsSeq;
  const r = await api("GET", "/api/looks").catch(() => null);
  if (seq !== lookOptionsSeq) return true;  // a newer refresh owns it
  if (!r || !r.looks) return false;
  customLookNames = r.looks.filter((l) => l.custom)
    .map((l) => l.name);
  // Presets tab unified browser shares this list (bundle 11):
  // it must not depend on the CC registry having loaded.
  presetBrowserLooks = r.looks;
  if (typeof renderPresets === "function") renderPresets();
  const sel = $("stage-look"), keep = sel.value;
  sel.innerHTML = '<option value="">None</option>' + r.looks.map((l) =>
    `<option value="${esc(l.name)}">${esc(l.name)}${l.custom ? " ★" : ""}</option>`).join("");
  const names = r.looks.map((l) => l.name);
  sel.value = (selectName !== undefined && names.includes(selectName))
    ? selectName
    : (names.includes(keep) ? keep : "");
  return true;
}
refreshLookOptions();
// One busy guard for save/export/delete/import: only delete had one,
// so a double-clicked Save/Import fired two writes and the slower
// status line won, whatever actually landed last.
let lookActionBusy = false;
function beginLookAction() {
  if (lookActionBusy) return false;
  lookActionBusy = true;
  ["look-save", "look-export", "look-delete", "look-import"]
    .forEach((id) => { $(id).disabled = true; });
  return true;
}
function endLookAction() {
  lookActionBusy = false;
  ["look-save", "look-export", "look-delete", "look-import"]
    .forEach((id) => { $(id).disabled = false; });
}
const LOOK_REFRESH_WARN = " ⚠ Stage look picker could not refresh" +
  " — it may be stale; reopen the tab or save again to re-sync.";
async function pickInto(id) {
  if (!window.amvfx) return;
  const picked = await window.amvfx.pickFile();
  if (picked) {
    $(id).value = picked;
    // Programmatic picks invalidate stale results like typing does.
    $(id).dispatchEvent(new Event("input"));
  }
}
// Stage & Looks result truth: a displayed composite/strip belongs to
// the exact inputs that produced it. Changing any input (typed,
// picked, or copied from the Relight job) drops in-flight responses
// and clears the old result instead of leaving it under new inputs.
let stageRunToken = 0, stageBusy = false;
function invalidateStageResult(announce) {
  stageRunToken++;
  const had = !$("stage-img").hidden || stageBusy;
  // Do NOT clear stageBusy/re-enable here: the in-flight request
  // is still writing the shared preview file, and a second run
  // started now raced it (token only chose the status line).
  // runStage's finally re-enables when the request settles.
  $("stage-img").hidden = true;
  $("stage-img").removeAttribute("src");
  // Before/shadow belong to the same composite: clear the
  // whole compare, never leave the old plate/shadow up under
  // new inputs with its buttons still armed.
  stageCompareReady = false;
  for (const id of ["stage-before-img", "stage-shadow-img"]) {
    const el = $(id);
    if (el) { el.hidden = true; el.removeAttribute("src"); }
  }
  if (typeof applyStageCompare === "function")
    applyStageCompare();
  if (announce && had)
    $("stage-status").textContent =
      "Inputs changed — composite again to preview the new setup.";
}
["stage-char", "stage-plate", "stage-frame", "stage-scale",
 "stage-cx", "stage-by", "stage-look", "stage-shadow-opacity",
 "stage-shadow-softness", "stage-rim",
 "stage-depth-order"].forEach((id) =>
  $(id).addEventListener("input", () => invalidateStageResult(true)));
// ---- Multi-character staging (bundle 17) ----
// Extra character rows beyond the primary: each has its own
// path (RGBA image or job folder), placement and depth order.
// The engine draws back-to-front by depth order; the status
// line names the draw order it used.
let stageExtras = [], stageExtraSeq = 0;
function renderStageExtras() {
  const host = $("stage-extras");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  stageExtras.forEach((extra, i) => {
    const row = document.createElement("div");
    row.className = "stage-extra-row";
    row.dataset.extraId = extra.id;
    const title = document.createElement("b");
    title.textContent = `Character ${i + 2}`;
    const path = document.createElement("input");
    path.id = `stage-extra-${extra.id}-path`;
    path.placeholder = "/path/to/character.png or job folder";
    path.value = extra.path;
    path.dataset.focusKey = `extra:${extra.id}:path`;
    path.setAttribute("aria-label",
      `Character ${i + 2} image or job folder`);
    path.addEventListener("input", () => {
      extra.path = path.value;
      invalidateStageResult(true);
    });
    const browse = document.createElement("button");
    browse.type = "button"; browse.textContent = "Browse…";
    browse.addEventListener("click", () =>
      pickInto(path.id));
    const num = (label, key, value, step, titleText) => {
      const wrap = document.createElement("label");
      wrap.textContent = label + " ";
      const input = document.createElement("input");
      input.type = "number"; input.step = step;
      input.value = value;
      input.dataset.focusKey = `extra:${extra.id}:${key}`;
      input.setAttribute("aria-label",
        `Character ${i + 2} ${label}`);
      if (titleText) input.title = titleText;
      input.addEventListener("input", () => {
        extra[key] = input.value;
        invalidateStageResult(true);
      });
      wrap.appendChild(input);
      return wrap;
    };
    const depth = num("Depth order", "depth_order",
      extra.depth_order, "1",
      "Smaller = farther back; larger = nearer");
    const scale = num("Scale", "scale", extra.scale, "0.05");
    scale.querySelector("input").placeholder = "auto";
    const cx = num("Centre X", "center_x", extra.center_x,
      "0.05");
    const by = num("Feet Y", "bottom_y", extra.bottom_y,
      "0.05");
    const remove = document.createElement("button");
    remove.type = "button"; remove.textContent = "Remove";
    remove.dataset.focusKey = `extra:${extra.id}:remove`;
    remove.setAttribute("aria-label",
      `Remove character ${i + 2}`);
    remove.addEventListener("click", () => {
      stageExtras = stageExtras.filter(
        (e) => e.id !== extra.id);
      renderStageExtras();
      invalidateStageResult(true);
      $("stage-status").textContent =
        `Character ${i + 2} removed — ` +
        `${stageExtras.length + 1} character(s) staged.`;
    });
    const pathRow = document.createElement("div");
    pathRow.className = "row stage-extra-path";
    pathRow.append(path, browse);
    const numRow = document.createElement("div");
    numRow.className = "row stage-extra-nums";
    numRow.append(depth, scale, cx, by, remove);
    row.append(title, pathRow, numRow);
    host.appendChild(row);
  });
  restoreFocusKey(host, focusKey);
}
function addStageCharacter() {
  if (stageExtras.length >= 11) {
    $("stage-status").textContent =
      "12 characters is the stage limit.";
    return;
  }
  const charNo = stageExtras.length + 2;
  stageExtras.push({
    id: ++stageExtraSeq, path: "",
    depth_order: String(charNo - 1), scale: "",
    center_x: charNo % 2 ? "0.3" : "0.7", bottom_y: "1",
  });
  renderStageExtras();
  invalidateStageResult(true);
  const input = document.querySelector(
    `#stage-extra-${stageExtraSeq}-path`);
  if (input) input.focus();
  $("stage-status").textContent =
    `Character ${charNo} added — pick its image/job folder, ` +
    "place it, and set depth order (smaller = farther " +
    "back, larger = in front).";
}
function collectStageExtras() {
  const out = [];
  for (let i = 0; i < stageExtras.length; i++) {
    const extra = stageExtras[i];
    const label = `Character ${i + 2}`;
    if (!String(extra.path || "").trim())
      return { error: `${label} has no image/job folder — ` +
        "pick one or remove the row." };
    const spec = { character: extra.path.trim(),
                   name: label };
    for (const [key, fieldName] of [
        ["depth_order", "Depth order"],
        ["center_x", "Centre X"], ["bottom_y", "Feet Y"]]) {
      if (extra[key] === "" ||
          !Number.isFinite(Number(extra[key])))
        return { error: `${label} ${fieldName} must be a number.` };
      spec[key] = Number(extra[key]);
    }
    if (extra.scale !== "") {
      if (!Number.isFinite(Number(extra.scale)))
        return { error: `${label} Scale must be a number, ` +
          "or empty for auto." };
      spec.scale = Number(extra.scale);
    }
    out.push(spec);
  }
  return { characters: out };
}
$("stage-add-character").addEventListener("click",
  addStageCharacter);
renderStageExtras();
let looksPreviewToken = 0, looksApplyToken = 0, looksBusy = false;
let looksApplyBusy = false;
function invalidateLooksPreviews(announce) {
  looksPreviewToken++;
  looksApplyToken++;
  // Busy flags stay set until the in-flight preview/apply settles:
  // clearing them here let a second preview prune the first one's
  // thumbnails and a second apply write the same output/.cube.
  const had = $("looks-strip").children.length > 0 || looksBusy;
  $("looks-strip").innerHTML = "";
  if (announce && had)
    $("looks-status").textContent =
      "Image/frame changed — preview looks again for the new frame.";
}
["looks-image", "looks-frame"].forEach((id) =>
  $(id).addEventListener("input", () => invalidateLooksPreviews(true)));
$("stage-char-pick").addEventListener("click", () => pickInto("stage-char"));
$("stage-char-job").addEventListener("click", () => {
  $("stage-char").value = $("rel-job").value;
  $("stage-char").dispatchEvent(new Event("input")); });
$("looks-job").addEventListener("click", () => {
  $("looks-image").value = $("rel-job").value;
  $("looks-image").dispatchEvent(new Event("input")); });
$("stage-plate-pick").addEventListener("click", () => pickInto("stage-plate"));

// ---- Stage picker previews + before/after/shadow compare ----
// (bundle 10) Character/plate fields preview what they point
// at (still, job-frame still, job video poster, or an honest
// no-preview note for EXR/missing), and the composite compares
// against the plate-only before frame and the shadow pass the
// engine already returns.
let stageCompareMode = "after";
let stageCompareReady = false;
function applyStageCompare(mode) {
  if (mode) stageCompareMode = mode;
  const wrap = $("stage-compare");
  const after = $("stage-img"), before = $("stage-before-img"),
    shadow = $("stage-shadow-img");
  if (!wrap || !after) return;
  document.querySelectorAll("[data-stage-compare]")
    .forEach((btn) => {
      const on = btn.dataset.stageCompare === stageCompareMode;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-pressed", String(on));
      btn.disabled = !stageCompareReady;
    });
  const splitLabel = document.querySelector(".stage-split-label");
  if (splitLabel)
    splitLabel.hidden = !(stageCompareReady &&
      stageCompareMode === "split");
  if (!stageCompareReady) {
    wrap.hidden = true;
    after.hidden = true;
    if (before) before.hidden = true;
    if (shadow) shadow.hidden = true;
    return;
  }
  wrap.hidden = false;
  after.hidden = false;
  // The composite stays in flow (visibility, not display) in
  // before/shadow modes so the box keeps the plate's aspect
  // instead of collapsing around the absolute overlays.
  after.style.visibility =
    stageCompareMode === "after" ||
    stageCompareMode === "split" ? "visible" : "hidden";
  const split = Number(($("stage-split") || {}).value || 50);
  if (before) {
    before.hidden = !(stageCompareMode === "before" ||
      stageCompareMode === "split");
    before.style.clipPath = stageCompareMode === "split"
      ? `inset(0 ${100 - split}% 0 0)` : "";
  }
  if (shadow)
    shadow.hidden = stageCompareMode !== "shadow";
  document.querySelectorAll(".stage-compare-tag")
    .forEach((tag) => {
      tag.hidden = stageCompareMode !== "split";
    });
  after.alt = stageCompareMode === "shadow"
    ? "Stage shadow pass preview"
    : stageCompareMode === "before"
      ? "Background plate before compositing"
      : "Stage composite preview";
}
document.querySelectorAll("[data-stage-compare]")
  .forEach((btn) => btn.addEventListener("click", () =>
    applyStageCompare(btn.dataset.stageCompare)));
$("stage-split").addEventListener("input", () =>
  applyStageCompare());
const stagePickerSeq = { char: 0, plate: 0 };
const stagePickerTimers = {};
function stagePickerEls(which) {
  return {
    input: $(which === "char" ? "stage-char" : "stage-plate"),
    img: $(`stage-${which}-preview-img`),
    video: $(`stage-${which}-preview-video`),
    empty: document.querySelector(
      `#stage-${which}-preview .stage-picker-empty`),
    caption: $(`stage-${which}-preview-caption`),
  };
}
async function refreshStagePickerPreview(which) {
  const els = stagePickerEls(which);
  if (!els.input || !els.img) return;
  const seq = ++stagePickerSeq[which];
  const path = els.input.value.trim();
  const label = which === "char" ? "Character" : "Plate";
  const showEmpty = (text, caption) => {
    els.img.hidden = true;
    els.img.removeAttribute("src");
    els.video.hidden = true;
    els.video.removeAttribute("src");
    els.empty.hidden = false;
    els.empty.textContent = text;
    els.caption.textContent = caption;
  };
  if (!path) {
    showEmpty(`No ${which === "char" ? "character" : "plate"} ` +
      "picked yet", `${label} preview`);
    return;
  }
  const base = path.split(/[\\/]/).filter(Boolean).pop() || path;
  // Preview only: an empty/invalid frame previews frame 0;
  // Composite still refuses it via readStageNumbers.
  const frameText = $("stage-frame").value;
  const frameRaw = frameText === "" ? NaN : Number(frameText);
  const frame = Number.isInteger(frameRaw) && frameRaw >= 0
    ? frameRaw : 0;
  if (/\.(png|jpe?g|gif|webp|bmp|tiff?)$/i.test(path)) {
    const url = await fileUrl(path);
    if (seq !== stagePickerSeq[which]) return;
    els.video.hidden = true;
    els.empty.hidden = true;
    els.img.hidden = false;
    els.img.alt = `${label} preview: ${base}`;
    els.img.onerror = () => {
      if (seq !== stagePickerSeq[which]) return;
      showEmpty("Could not preview this image — check the " +
        "path still exists", `${label}: ${base}`);
    };
    els.img.src = url;
    els.caption.textContent = `${label}: ${base} (image)`;
    return;
  }
  // Job folder (or anything else): ask the engine what frames
  // it holds instead of guessing from the path shape.
  let info;
  try {
    info = await api("GET", "/api/job-frames",
      { job_dir: path, pass: "source" });
  } catch (e) { info = { error: e.message }; }
  if (seq !== stagePickerSeq[which]) return;
  if (info && Array.isArray(info.frames) && info.frames.length) {
    const idx = Math.min(frame, info.frames.length - 1);
    const url = await fileUrl(info.frames[idx]);
    if (seq !== stagePickerSeq[which]) return;
    els.video.hidden = true;
    els.empty.hidden = true;
    els.img.hidden = false;
    els.img.alt = `${label} preview: ${base} frame ${idx + 1}`;
    els.img.onerror = () => {
      if (seq !== stagePickerSeq[which]) return;
      showEmpty("Could not preview this job frame",
        `${label}: ${base}`);
    };
    els.img.src = url;
    els.caption.textContent = `${label}: ${base} · job frame ` +
      `${idx + 1}/${info.frames.length}` +
      (idx !== frame ? ` (frame ${frame + 1} clamped)` : "");
    return;
  }
  if (info && info.video) {
    const url = await fileUrl(info.video);
    if (seq !== stagePickerSeq[which]) return;
    els.img.hidden = true;
    els.empty.hidden = true;
    els.video.hidden = false;
    els.video.onerror = () => {
      if (seq !== stagePickerSeq[which]) return;
      showEmpty("Video job — poster could not load; " +
        "composite renders the frame", `${label}: ${base}`);
    };
    els.video.src = url;
    if (info.fps)
      els.video.addEventListener("loadedmetadata", () => {
        try {
          els.video.currentTime =
            Math.min(frame / info.fps,
              Math.max(0, (els.video.duration || 0) - 0.01));
        } catch (e) { /* poster at 0 is fine */ }
      }, { once: true });
    els.caption.textContent = `${label}: ${base} · video job` +
      (info.count ? ` · frame ${Math.min(frame + 1, info.count)}` +
        `/${info.count}` : "");
    return;
  }
  showEmpty((info && (info.warning || info.error)) ||
    "No still preview for this path — composite renders it",
    `${label}: ${base}`);
}
function scheduleStagePickerPreview(which) {
  clearTimeout(stagePickerTimers[which]);
  stagePickerTimers[which] = setTimeout(() =>
    refreshStagePickerPreview(which), 350);
}
["stage-char", "stage-plate"].forEach((id, i) =>
  $(id).addEventListener("input", () =>
    scheduleStagePickerPreview(i === 0 ? "char" : "plate")));
$("stage-frame").addEventListener("input", () => {
  scheduleStagePickerPreview("char");
  scheduleStagePickerPreview("plate");
});
$("stage-plate-job").addEventListener("click", () => {
  $("stage-plate").value = $("rel-job").value;
  $("stage-plate").dispatchEvent(new Event("input"));
});
$("stage-depth-mesh").addEventListener("click",
  () => exportDepthMesh("stage-status"));
$("stage-clean-plate").addEventListener("click", () => {
  const job = $("rel-job").value.trim().replace(/[\\/]+$/, "");
  if (!job) {
    $("stage-status").textContent =
      "Pick the Relight job first — the clean plate is exported " +
      "from it (Relight → Clean plate + background depth).";
    return;
  }
  $("stage-plate").value = job + "/clean_plate_export/clean_plate";
  $("stage-plate").dispatchEvent(new Event("input"));
  $("stage-status").textContent =
    "Background = clean plate from the Relight job. If the " +
    "preview is empty, export it first in Relight → Clean " +
    "plate + background depth.";
});
refreshStagePickerPreview("char");
refreshStagePickerPreview("plate");
applyStageCompare("after");

$("looks-pick").addEventListener("click", () => pickInto("looks-image"));
// Stage numbers: empty is NOT 0. Number("") === 0, so clearing
// Centre X slammed the character to the left edge, clearing Feet Y
// put its feet at the top, and clearing shadow/rim silently removed
// them; typed-but-invalid text also reads as "" (validity.badInput
// tells it apart from a genuinely empty Scale, which means auto).
// Refuse by field name, with the default, before any request.

const STAGE_TOOLS = [{"key": "opacity", "label": "opacity", "def": 1.0, "min": 0, "max": 1, "step": 0.01}, {"key": "scale_x", "label": "scale x", "def": 1.0, "min": 0.1, "max": 4, "step": 0.01}, {"key": "scale_y", "label": "scale y", "def": 1.0, "min": 0.1, "max": 4, "step": 0.01}, {"key": "rotation_deg", "label": "rotation deg", "def": 0.0, "min": -180, "max": 180, "step": 1}, {"key": "flip_horizontal", "label": "flip horizontal", "def": 0.0, "min": 0, "max": 1, "step": 1}, {"key": "feather", "label": "feather", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "erode_alpha", "label": "erode alpha", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "dilate_alpha", "label": "dilate alpha", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "outline_width", "label": "outline width", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "outline_strength", "label": "outline strength", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "glow_strength", "label": "glow strength", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "shadow_offset_x", "label": "shadow offset x", "def": 0.0, "min": -128, "max": 128, "step": 1}, {"key": "shadow_offset_y", "label": "shadow offset y", "def": 0.0, "min": -128, "max": 128, "step": 1}, {"key": "shadow_blur_extra", "label": "shadow blur extra", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "shadow_color_mix", "label": "shadow color mix", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "contact_radius", "label": "contact radius", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "reflection_opacity", "label": "reflection opacity", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "reflection_blur", "label": "reflection blur", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "reflection_offset", "label": "reflection offset", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "color_match", "label": "color match", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "temperature_match", "label": "temperature match", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "brightness_match", "label": "brightness match", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "contrast_match", "label": "contrast match", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "saturation_match", "label": "saturation match", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "fog_strength", "label": "fog strength", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "depth_blur", "label": "depth blur", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "rim_width", "label": "rim width", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "rim_color_mix", "label": "rim color mix", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "light_wrap", "label": "light wrap", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "ambient_occlusion", "label": "ambient occlusion", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "ground_darkening", "label": "ground darkening", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "backdrop_blur", "label": "backdrop blur", "def": 0.0, "min": 0, "max": 64, "step": 1}, {"key": "backdrop_dim", "label": "backdrop dim", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "backdrop_saturation", "label": "backdrop saturation", "def": 1.0, "min": 0, "max": 2, "step": 0.01}, {"key": "character_saturation", "label": "character saturation", "def": 1.0, "min": 0, "max": 2, "step": 0.01}, {"key": "character_brightness", "label": "character brightness", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "character_contrast", "label": "character contrast", "def": 1.0, "min": 0, "max": 2, "step": 0.01}, {"key": "character_temperature", "label": "character temperature", "def": 0.0, "min": -1, "max": 1, "step": 0.01}, {"key": "character_sharpen", "label": "character sharpen", "def": 0.0, "min": 0, "max": 2, "step": 0.01}, {"key": "character_blur", "label": "character blur", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "grain_match", "label": "grain match", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "vignette", "label": "vignette", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "blend_screen", "label": "blend screen", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "blend_multiply", "label": "blend multiply", "def": 0.0, "min": 0, "max": 1, "step": 0.01}, {"key": "blend_overlay", "label": "blend overlay", "def": 0.0, "min": 0, "max": 1, "step": 0.01}];
function syncStageToolValue(key) {
  const el = $("stage-x-" + key), out = $("stage-x-" + key + "-value");
  if (el && out) out.textContent = String(Number(el.value));
}
// The 45 stage tools get the same treatment as the look
// sliders: categorised collapsible groups (first open),
// changed-count badges and a search filter, built once with
// ids (stage-x-<key>) and listeners preserved.
const STAGE_TOOL_GROUPS = [
  ["Placement & Alpha", ["opacity", "scale_x", "scale_y",
    "rotation_deg", "flip_horizontal", "feather",
    "erode_alpha", "dilate_alpha"]],
  ["Outline, Glow & Shadow", ["outline_width",
    "outline_strength", "glow_strength", "shadow_offset_x",
    "shadow_offset_y", "shadow_blur_extra", "shadow_color_mix",
    "contact_radius"]],
  ["Reflection & Match", ["reflection_opacity",
    "reflection_blur", "reflection_offset", "color_match",
    "temperature_match", "brightness_match", "contrast_match",
    "saturation_match"]],
  ["Atmosphere & Backdrop", ["fog_strength", "depth_blur",
    "rim_width", "rim_color_mix", "light_wrap",
    "ambient_occlusion", "ground_darkening", "backdrop_blur",
    "backdrop_dim", "backdrop_saturation"]],
  ["Character Finish", ["character_saturation",
    "character_brightness", "character_contrast",
    "character_temperature", "character_sharpen",
    "character_blur", "grain_match", "vignette",
    "blend_screen", "blend_multiply", "blend_overlay"]],
];
function refreshStageToolBadges() {
  const defaults = Object.fromEntries(
    STAGE_TOOLS.map((t) => [t.key, t.def]));
  document.querySelectorAll(".stage-tool-group")
    .forEach((group) => {
      let dirty = 0;
      group.querySelectorAll("[data-stage-tool]")
        .forEach((label) => {
          const key = label.dataset.stageTool;
          if (Number($("stage-x-" + key).value) !==
              defaults[key]) dirty++;
        });
      const badge = group.querySelector(".stage-tool-badge");
      if (badge) {
        badge.hidden = !dirty;
        badge.textContent = dirty ? String(dirty) : "";
        badge.title = dirty
          ? `${dirty} changed tool(s) in this group` : "";
      }
    });
}
function applyStageToolSearch() {
  const input = $("stage-tool-search");
  const query = input ? input.value.trim().toLowerCase() : "";
  let anyHit = false;
  document.querySelectorAll(".stage-tool-group")
    .forEach((group, i) => {
      let hit = false;
      group.querySelectorAll("[data-stage-tool]")
        .forEach((label) => {
          label.hidden = !!query &&
            !label.textContent.toLowerCase().includes(query) &&
            !label.dataset.stageTool.includes(query);
          if (!label.hidden) hit = true;
        });
      group.hidden = !hit;
      if (hit) anyHit = true;
      group.open = query ? hit
        : (typeof panelOpenSaved === "function"
           ? panelOpenSaved(group, i === 0) : i === 0);
    });
  const empty = $("stage-tool-search-empty");
  if (empty) empty.hidden = anyHit;
}
function buildStageTools() {
  const host = $("stage-tools");
  if (!host || host.children.length) return;
  // Backend-true ranges/steps per tool (STAGE_TOOLS mirrors the
  // stage engine): the old uniform -2..2 made e.g. feather 32px
  // or rotation 90 unreachable and opacity >1 meaningless.
  const byKey = Object.fromEntries(
    STAGE_TOOLS.map((t) => [t.key, t]));
  const grouped = new Set(
    STAGE_TOOL_GROUPS.flatMap(([, keys]) => keys));
  host.innerHTML = STAGE_TOOL_GROUPS.map(([name, keys], i) => {
    const all = i === STAGE_TOOL_GROUPS.length - 1
      ? [...keys, ...STAGE_TOOLS.map((t) => t.key)
          .filter((k) => !grouped.has(k))]
      : keys;
    const sliders = all.map((key) => {
      const t = byKey[key];
      return `<label data-stage-tool="${t.key}">` +
        `<span class="slider-head">${t.label} ` +
        `<output class="slider-value" ` +
        `id="stage-x-${t.key}-value" for="stage-x-${t.key}">` +
        `${t.def}</output></span>` +
        `<input type="range" id="stage-x-${t.key}" ` +
        `min="${t.min}" max="${t.max}" step="${t.step}" ` +
        `value="${t.def}"></label>`;
    }).join("");
    return `<details class="stage-tool-group" ` +
      `data-stage-tool-group="${esc(name)}"` +
      (i === 0 ? " open" : "") + `><summary>${esc(name)} ` +
      '<span class="dirty-badge stage-tool-badge" hidden>' +
      "</span></summary>" +
      `<div class="stage-tool-group-body sliders">` +
      sliders + "</div></details>";
  }).join("");
  host.querySelectorAll("input").forEach((el) =>
    el.addEventListener("input", () => {
      syncStageToolValue(el.id.slice("stage-x-".length));
      refreshStageToolBadges();
      // A stage-tool change invalidates the composite on screen,
      // like every other stage input.
      invalidateStageResult(true);
    }));
  const search = $("stage-tool-search");
  if (search && !search.dataset.bound) {
    search.dataset.bound = "1";
    search.addEventListener("input", applyStageToolSearch);
  }
  refreshStageToolBadges();
}
function collectStageOptions() {
  buildStageTools();
  const out = {};
  for (const t of STAGE_TOOLS) {
    const el = $("stage-x-" + t.key);
    if (el && Number(el.value) !== t.def) out[t.key] = Number(el.value);
  }
  return out;
}
buildStageTools();
function readStageNumbers() {
  const fields = [["stage-cx", "Centre X", "0.5"],
    ["stage-by", "Feet Y", "1"],
    ["stage-shadow-opacity", "Shadow opacity", "0.55"],
    ["stage-shadow-softness", "Shadow softness", "6"],
    ["stage-rim", "Rim strength", "0.8"]];
  const out = {};
  for (const [id, label, dflt] of fields) {
    const el = $(id);
    if (el.value === "" || el.validity.badInput ||
        !Number.isFinite(Number(el.value)))
      return { error: `${label} must be a number ` +
        `(default ${dflt}) — an empty field is not 0. ` +
        "Fix it, or use Reset placement." };
    out[id] = Number(el.value);
  }
  const frameEl = $("stage-frame");
  if (frameEl.value === "" || frameEl.validity.badInput ||
      !Number.isInteger(Number(frameEl.value)) ||
      Number(frameEl.value) < 0)
    return { error: "Job frame must be a whole number 0 or " +
      "higher (0 = first frame) — fix it before compositing." };
  out.frame = Number(frameEl.value);
  const scaleEl = $("stage-scale");
  if (scaleEl.validity.badInput ||
      (scaleEl.value !== "" && !Number.isFinite(Number(scaleEl.value))))
    return { error: "Scale must be a number, or empty for auto." };
  if (scaleEl.value !== "") out.scale = Number(scaleEl.value);
  return out;
}
$("stage-reset").addEventListener("click", () => {
  $("stage-frame").value = "0";
  $("stage-scale").value = "";
  $("stage-cx").value = "0.5";
  $("stage-by").value = "1";
  $("stage-shadow-opacity").value = "0.55";
  $("stage-shadow-softness").value = "6";
  $("stage-rim").value = "0.8";
  $("stage-look").value = "";
  $("stage-depth-order").value = "0";
  stageExtras = [];
  renderStageExtras();
  // Reset means the XYZ light too: leaving a behind-character
  // light armed after "Reset placement" kept the shadow falling
  // toward camera under a status line claiming defaults.
  $("stage-light-align").value = "";
  $("stage-light-x").value = "0.55";
  $("stage-light-y").value = "1.35";
  $("stage-light-z").value = "0.65";
  if (typeof syncStageLightPad === "function") syncStageLightPad();
  // Reset means the stage tools too, not just placement.
  buildStageTools();
  for (const t of STAGE_TOOLS) {
    const el = $("stage-x-" + t.key);
    if (el) el.value = t.def;
    syncStageToolValue(t.key);
  }
  refreshStageToolBadges();
  invalidateStageResult(false);
  $("stage-status").textContent =
    "Placement reset: centred, feet at plate bottom, auto scale, " +
    "extra characters removed, depth order 0, " +
    "default shadow/rim, light back to three-quarter XYZ, " +
    "stage tools at defaults, no finish " +
    "look — composite again to preview.";
});
async function runStage(outPath) {
  if (stageBusy) return;
  if (!$("stage-char").value.trim() || !$("stage-plate").value.trim()) {
    $("stage-status").textContent = "Error: pick a character " +
      "(image or generated job folder) and a plate image first — " +
      "both are needed to composite.";
    return;
  }
  const nums = readStageNumbers();
  if (nums.error) {
    $("stage-status").textContent = "Error: " + nums.error;
    return;
  }
  const extras = collectStageExtras();
  if (extras.error) {
    $("stage-status").textContent = "Error: " + extras.error;
    return;
  }
  const depthOrderEl = $("stage-depth-order");
  if (depthOrderEl.value === "" ||
      !Number.isFinite(Number(depthOrderEl.value))) {
    $("stage-status").textContent =
      "Error: Depth order must be a number (smaller = " +
      "farther back).";
    return;
  }
  const token = ++stageRunToken;
  stageBusy = true;
  $("stage-run").disabled = true;
  $("stage-save").disabled = true;
  $("stage-status").textContent = "Compositing…";
  const body = { character: $("stage-char").value,
    plate: $("stage-plate").value,
    frame: nums.frame,
    center_x: nums["stage-cx"],
    bottom_y: nums["stage-by"],
    shadow_opacity: nums["stage-shadow-opacity"],
    shadow_softness: nums["stage-shadow-softness"],
    rim_strength: nums["stage-rim"],
    look: $("stage-look").value || undefined,
    alpha_quality: Number($("stage-alpha-quality").value),
    light_position: $("stage-light-align").value ||
      [Number($("stage-light-x").value),
       Number($("stage-light-y").value),
       Number($("stage-light-z").value)],
    stage_options: collectStageOptions(),
    depth_order: Number(depthOrderEl.value) };
  if (extras.characters.length)
    body.characters = extras.characters;
  if (nums.scale !== undefined) body.scale = nums.scale;
  if (outPath) body.out = outPath;
  let r;
  try {
    r = await api("POST", "/api/stage", body)
      .catch((e) => ({ error: e.message }));
  } finally {
    stageBusy = false;
    $("stage-run").disabled = false;
    $("stage-save").disabled = false;
  }
  if (token !== stageRunToken) return; // inputs changed / newer run won
  if (!r || r.error) {
    invalidateStageResult(false); // never leave the old composite up
    $("stage-status").textContent = "Error: " + ((r && r.error) || "failed");
    showToast("Stage composite failed: " +
      ((r && r.error) || "failed"), "error", {
        actionLabel: "View", onAction: () => goto("stage") });
    return;
  }
  $("stage-img").src = await fileUrl(r.path) + "&t=" + Date.now();
  if (r.plate_path)
    $("stage-before-img").src =
      await fileUrl(r.plate_path) + "&t=" + Date.now();
  if (r.shadow_path)
    $("stage-shadow-img").src =
      await fileUrl(r.shadow_path) + "&t=" + Date.now();
  if (token !== stageRunToken) return;
  stageCompareReady = true;
  applyStageCompare(); // keeps the chosen compare mode
  $("stage-img").hidden = false;
  const s = r.plate_sample || {};
  const fi = r.frame_info;
  $("stage-status").textContent =
    (fi ? `Job frame ${fi.frame + 1}/${fi.frame_count} · alpha: ` +
      `${fi.alpha_from || "none (opaque)"} · depth: ` +
      `${fi.depth_from || "none"} · ` : "") +
    ((r.characters || []).length
      ? `${r.characters.length} characters, back-to-front: ` +
        r.characters.map((c) =>
          `${c.name} (depth ${c.depth_order})`).join(" → ") +
        " · "
      : "") +
    `Plate light azimuth ${Math.round(s.azimuth_deg || 0)}° ` +
    `(confidence ${Math.round((s.direction_confidence || 0) * 100)}%) · ` +
    ((r.warnings || []).join(" ") ? (r.warnings.join(" ") + " · ") : "") +
    // A preview lands in the overwritten preview file; only an
    // explicit Save composite path is a kept file. Say which.
    (outPath ? `saved ${r.path}`
             : `preview ${r.path} (Save composite… keeps a copy)`);
  if (outPath)
    showToast("Stage composite saved", "success", {
      actionLabel: "View", onAction: () => goto("stage") });
  else if ((r.warnings || []).length)
    showToast("Stage composite: " + r.warnings.join(" "),
      "warning", { actionLabel: "View",
        onAction: () => goto("stage") });
}
$("stage-run").addEventListener("click", () => runStage(""));
$("stage-save").addEventListener("click", async () => {
  if (stageBusy) return;
  if (!window.amvfx || !window.amvfx.saveFile) {
    $("stage-status").textContent =
      "Save composite needs the desktop app's save dialog.";
    return;
  }
  const outPath = await window.amvfx.saveFile("amvfx-stage.png")
    .catch(() => "");
  if (!outPath) {
    $("stage-status").textContent = "Save cancelled — nothing written.";
    return;
  }
  runStage(outPath);
});
$("looks-previews").addEventListener("click", async () => {
  if (looksBusy) return;
  // Snapshot: thumbnails apply to THIS image/frame even if the fields
  // are edited afterwards (editing also clears the strip).
  const frameEl = $("looks-frame");
  if (frameEl.value === "" || frameEl.validity.badInput ||
      !Number.isInteger(Number(frameEl.value)) ||
      Number(frameEl.value) < 0) {
    $("looks-status").textContent = "Error: Frame must be a whole " +
      "number 0 or higher (0 = first frame) — fix it before " +
      "previewing looks.";
    return;
  }
  const snapshot = { image: $("looks-image").value,
    frame: Number(frameEl.value) };
  const token = ++looksPreviewToken;
  looksBusy = true;
  $("looks-previews").disabled = true;
  $("looks-status").textContent = "Rendering looks on your image…";
  let r;
  try {
    r = await api("POST", "/api/looks/previews", snapshot)
      .catch((e) => ({ error: e.message }));
  } finally {
    looksBusy = false;
    $("looks-previews").disabled = false;
  }
  if (token !== looksPreviewToken) return; // newer preview/input won
  if (!r || r.error) {
    invalidateLooksPreviews(false); // never leave the old strip up
    $("looks-status").textContent = "Error: " + ((r && r.error) || "failed");
    return;
  }
  $("looks-status").textContent = (r.frame_info
    ? `Job frame ${r.frame_info.frame + 1}/${r.frame_info.frame_count}. `
    : "") + `${r.preview_count ?? (r.previews || []).length} look ` +
    `previews (${r.custom_count ?? 0} custom ★) on your image. ` +
    ((r.warnings || []).length ? `⚠ ${r.warnings.join("; ")}. ` : "") +
    "Click a look to apply it full-size + export its .cube.";
  const strip = $("looks-strip");
  strip.innerHTML = "";
  for (const p of r.previews || []) {
    const b = document.createElement("button");
    b.className = "thumb";
    const img = document.createElement("img");
    img.src = await fileUrl(p.path) + "&t=" + Date.now();
    if (token !== looksPreviewToken) return;
    img.alt = p.name + " look preview";
    const label = document.createElement("span");
    label.textContent = p.name + (p.custom ? " ★" : "");
    b.append(img, label);
    b.addEventListener("click", async () => {
      // Single-flight: two thumbnail clicks raced two applies
      // writing the same output image/.cube; the token only
      // decided which status line survived, not which file did.
      if (looksApplyBusy) return;
      looksApplyBusy = true;
      const token = ++looksApplyToken;
      setLookSliders(p.look || {});
      $("look-name").value = p.custom ? p.name : "";
      $("looks-status").textContent =
        `Applying ${p.name} to frame ${snapshot.frame + 1} of ` +
        `${snapshot.image}…`;
      let a;
      try {
        a = await api("POST", "/api/looks/apply",
          { image: snapshot.image, look: p.name, export_cube: true,
            frame: snapshot.frame })
          .catch((e) => ({ error: e.message }));
      } finally { looksApplyBusy = false; }
      if (token !== looksApplyToken) return; // input changed mid-apply
      $("looks-status").textContent = (!a || a.error)
        ? "Error: " + ((a && a.error) || "failed")
        : `Applied ${p.name} (frame ${snapshot.frame + 1}): ` +
          `${a.out} · LUT ${a.exported_cube}` +
          ((a.warnings || []).length
            ? ` · ⚠ ${a.warnings.join("; ")}` : "");
    });
    strip.appendChild(b);
  }
});
$("look-save").addEventListener("click", async () => {
  const look = { name: $("look-name").value.trim() };
  if (!look.name) {
    $("looks-status").textContent =
      "Name your custom look first — an unnamed save would " +
      "overwrite the previous unnamed look.";
    return;
  }
  const existing = existingCustomName(customLookNames, look.name);
  if (existing && !confirmReplaceCustom("look", existing)) {
    $("looks-status").textContent =
      `Save cancelled — existing look “${existing}” kept.`;
    return;
  }
  if (!beginLookAction()) return;
  try {
    LOOK_FIELDS.forEach(([f]) => { look[f] = Number($("look-" + f).value); });
    const r = await api("POST", "/api/custom-look", { look })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      $("looks-status").textContent =
        "Error: " + ((r && r.error) || "failed");
      showToast("Look save failed: " +
        ((r && r.error) || "failed"), "error");
      return;
    }
    const refreshed = await refreshLookOptions(r.saved || look.name);
    $("looks-status").textContent = (r.replaced
        ? `Replaced custom look “${r.replaced}” — kept across updates.`
        : `Saved custom look “${r.saved || look.name}” — ` +
          "kept across updates.") +
      ((r.warnings || []).length
        ? ` ⚠ ${r.warnings.join("; ")}` : "") +
      (refreshed ? " Selected in Stage." : LOOK_REFRESH_WARN);
    showToast((r.replaced ? "Replaced" : "Saved") +
      ` custom look “${r.replaced || r.saved || look.name}”`,
      (r.warnings || []).length || !refreshed
        ? "warning" : "success", {
        actionLabel: "Open Presets",
        onAction: () => goto("presets") });
  } finally { endLookAction(); }
});

$("look-export").addEventListener("click", async () => {
  const name = $("look-name").value.trim();
  if (!name) { $("looks-status").textContent =
    "Name your saved custom look first, then export it."; return; }
  if (!beginLookAction()) return;
  try {
    const r = await api("POST", "/api/custom-look", { export: name })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error || !r.export) {
      $("looks-status").textContent = "Error: " +
        ((r && r.error) || "export failed (save the look first?)");
      return;
    }
    downloadJson(r.export,
      name.replace(/[^\w-]+/g, "-") + ".amvfx-look.json");
    $("looks-status").textContent = "Exported look \u201c" + name + "\u201d as a shareable file.";
  } finally { endLookAction(); }
});
$("look-delete").addEventListener("click", async () => {
  // The API could always delete a custom look, but the desktop
  // offered no way to do it — a saved look was permanent unless
  // the user hand-edited custom_looks.json.
  const lookName = $("look-name").value.trim();
  if (!lookName) { $("looks-status").textContent =
    "Name the saved custom look to delete first."; return; }
  if (!confirm(`Delete custom look “${lookName}”? ` +
      "This cannot be undone — export it first if you want a copy."))
    return;
  if (!beginLookAction()) return;
  try {
    const r = await api("POST", "/api/custom-look",
      { name: lookName, delete: true }).catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      $("looks-status").textContent = "Delete failed: " +
        ((r && r.error) || "failed");
      return;
    }
    if ($("look-name").value.trim() === lookName) $("look-name").value = "";
    const refreshed = await refreshLookOptions();
    $("looks-status").textContent =
      `Deleted custom look “${r.deleted || lookName}”.` +
      (refreshed ? "" : LOOK_REFRESH_WARN);
  } finally { endLookAction(); }
});
$("look-import").addEventListener("click", () => {
  if (!lookActionBusy) $("look-import-file").click();
});
$("look-import-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file || !beginLookAction()) return;
  try {
    const data = JSON.parse(await file.text());
    const importName = data && data.look && data.look.name;
    const existing = existingCustomName(customLookNames, importName);
    if (existing && !confirmReplaceCustom("look", existing)) {
      $("looks-status").textContent =
        `Import cancelled — existing look “${existing}” kept.`;
      return;
    }
    const r = await api("POST", "/api/custom-look", { import: data });
    if (!r || r.error) throw new Error((r && r.error) || "import failed");
    const refreshed = await refreshLookOptions(r.saved || importName);
    $("looks-status").textContent = (r.replaced
      ? `Replaced custom look “${r.replaced}” with the imported ` +
        `“${r.saved || importName}” — it now appears in previews ` +
        "and Stage."
      : `Imported look “${r.saved || importName}” — it now ` +
        "appears in previews and Stage.") +
      ((r.warnings || []).length
        ? ` ⚠ ${r.warnings.join("; ")}` : "") +
      (refreshed ? " Selected in Stage." : LOOK_REFRESH_WARN);
  } catch (err) {
    $("looks-status").textContent = "Import failed: " + err.message;
  } finally { endLookAction(); }
});

// ---- changelog: latest update + full archive ----
function changelogHtml(entry) {
  if (!entry) return "<p class='hint'>No changelog yet.</p>";
  return `<h3>${esc(entry.version)} <span class="pill">${esc(entry.date)}</span></h3>` +
    "<ul>" + entry.items.map((i) => `<li>${esc(i)}</li>`).join("") + "</ul>";
}
async function loadChangelog() {
  const r = await api("GET", "/api/changelog").catch(() => null);
  if (!r) return;
  $("latest-update").innerHTML = changelogHtml(r.latest);
  renderUpdateChangelog(r.archive || []);
  $("archive-list").innerHTML = (r.archive || []).length
    ? (r.archive || []).map((e) =>
    `<div class="card archive-card">${changelogHtml(e)}</div>`
  ).join("")
    : "<p class='hint empty-state'>No update archive yet.</p>";
}
loadChangelog();

// ---- Color Correction studio (v0.260.0) ----
// MBL-style fixed-height tab: Looks browser (left), preview +
// scopes (centre), Tools grid + inspector (right), layer chain
// (bottom). Layers are schema-v2 stack entries; the registry is
// the 62 compound effects / 342 typed params from GET /api/effects.
// Live preview is debounced through POST /api/effects/apply,
// which returns before_path + before_scopes for compare/scopes.
// Rebuilding a container (chain cards, chips, inspector) used to
// drop keyboard focus to <body> on every bypass/lock/move/chip
// click. Controls carry data-focus-key; capture before a rebuild
// and restore after, but only if focus was actually lost (never
// steal it from wherever the user moved it).
function stashFocusKey(container, el) {
  if (container && el && el.dataset && el.dataset.focusKey)
    container.dataset.pendingFocusKey = el.dataset.focusKey;
}
function captureFocusKey(container) {
  const active = document.activeElement;
  return container && active && container.contains(active)
    ? active.dataset.focusKey || null : null;
}
function restoreFocusKey(container, key) {
  if (!container) return;
  // A click handler that disables its own button (model install,
  // extension toggle, preset delete) drops focus to <body>
  // before the rebuild, so capture-at-rebuild sees nothing;
  // those handlers stash the key on the container first.
  key = key || container.dataset.pendingFocusKey;
  if (!key) return;
  if (document.activeElement &&
      document.activeElement !== document.body) {
    delete container.dataset.pendingFocusKey;
    return;
  }
  const el = [...container.querySelectorAll("[data-focus-key]")]
    .find((e) => e.dataset.focusKey === key);
  // A rebuild during the busy window recreates the button
  // disabled; focusing it is a no-op, so keep the pending key
  // for the post-busy restore instead of consuming it here.
  if (el && el.disabled) return;
  delete container.dataset.pendingFocusKey;
  if (el) el.focus();
}
let ccRegistry = [], ccCategories = [], ccStages = [];
let ccBlendModes = ["normal"], ccTargets = ["frame", "subject",
  "background"];
let ccPresets = {}, ccLooks = [];
let ccLookThumbs = {}, ccPresetThumbs = {};
let ccStack = [], ccSelected = "", ccSelectedPreset = "";
let ccStageFilter = "All", ccLookCat = "All";
let ccChainView = "cards";  // cards | nodes (bundle 15)
let ccScopesAfter = null, ccScopesBefore = null;
let ccPreviewTimer = null, ccPreviewSeq = 0, ccUid = 0;

function ccDescriptor(id) {
  return ccRegistry.find((e) => e.id === id) || null;
}
function ccClone(v) {
  return v === undefined ? undefined
    : JSON.parse(JSON.stringify(v));
}
function ccDefaultParams(desc) {
  const params = {};
  for (const [name, spec] of Object.entries(desc.params || {}))
    params[name] = ccClone(spec.default);
  return params;
}
function ccNewLayer(effectId, params, name) {
  const desc = ccDescriptor(effectId);
  if (!desc) return null;
  return {
    uid: "cc" + (++ccUid) + "-" + Date.now().toString(36),
    effect_id: desc.id, name: name || desc.label,
    enabled: true, opacity: 1, blend: "normal",
    target: "frame", locked: false,
    params: { ...ccDefaultParams(desc), ...ccClone(params || {}) },
  };
}
function ccIsGroup(layer) {
  return !!(layer && layer.group);
}
function ccFindLayer(uid, list, group) {
  const entries = list || ccStack;
  for (let i = 0; i < entries.length; i++) {
    if (entries[i].uid === uid)
      return { layer: entries[i], parent: entries,
               index: i, group: group || null };
    if (ccIsGroup(entries[i])) {
      const found = ccFindLayer(uid, entries[i].children,
                                entries[i]);
      if (found) return found;
    }
  }
  return null;
}
function ccEffectLayers(list) {
  const out = [];
  for (const layer of list || ccStack) {
    if (ccIsGroup(layer))
      out.push(...ccEffectLayers(layer.children));
    else out.push(layer);
  }
  return out;
}
function ccFreshUids(layer) {
  layer.uid = "cc" + (++ccUid) + "-" + Date.now().toString(36);
  if (ccIsGroup(layer))
    layer.children.forEach(ccFreshUids);
  return layer;
}
function ccNormalizeLayer(entry) {
  if (!entry || typeof entry !== "object") return null;
  if (entry.group || Array.isArray(entry.children)) {
    const group = {
      uid: entry.uid ? String(entry.uid)
        : "cc" + (++ccUid) + "-" + Date.now().toString(36),
      group: true, effect_id: null,
      name: String(entry.name || "Group").slice(0, 120),
      enabled: entry.enabled !== false,
      opacity: typeof entry.opacity === "number"
        ? Math.min(1, Math.max(0, entry.opacity)) : 1,
      blend: ccBlendModes.includes(entry.blend)
        ? entry.blend : "normal",
      target: "frame", locked: !!entry.locked,
      collapsed: !!entry.collapsed,
      children: (entry.children || [])
        .map(ccNormalizeLayer).filter(Boolean),
    };
    return group;
  }
  const layer = ccNewLayer(entry.effect_id || entry.id,
                           entry.params || {}, entry.name);
  if (!layer) return null;
  if (entry.uid) layer.uid = String(entry.uid);
  layer.enabled = entry.enabled !== false;
  const opacity = entry.opacity !== undefined
    ? entry.opacity : entry.mix;
  if (typeof opacity === "number")
    layer.opacity = Math.min(1, Math.max(0, opacity));
  if (ccBlendModes.includes(entry.blend)) layer.blend = entry.blend;
  if (ccTargets.includes(entry.target)) layer.target = entry.target;
  layer.locked = !!entry.locked;
  if (entry.window && typeof entry.window === "object")
    layer.window = ccClone(entry.window);
  if (entry.lut && typeof entry.lut === "object")
    layer.lut = ccClone(entry.lut);
  return layer;
}
function ccSerializeLayer(l) {
  if (ccIsGroup(l)) {
    return {
      uid: l.uid, group: true, name: l.name,
      enabled: l.enabled, opacity: l.opacity, blend: l.blend,
      locked: l.locked, collapsed: !!l.collapsed,
      children: l.children.map(ccSerializeLayer),
    };
  }
  const out = {
    uid: l.uid, effect_id: l.effect_id, name: l.name,
    enabled: l.enabled, opacity: l.opacity, blend: l.blend,
    target: l.target, locked: l.locked,
    params: ccClone(l.params),
  };
  if (l.window) out.window = ccClone(l.window);
  if (l.lut) out.lut = ccClone(l.lut);
  return out;
}
function ccSerializeStack() {
  return ccStack.map(ccSerializeLayer);
}
function ccSelectedLayer() {
  const found = ccFindLayer(ccSelected);
  return found ? found.layer : null;
}
function ccStatus(msg) {
  const el = $("cc-status");
  if (el) el.textContent = msg;
}
function ccJob() {
  return ($("cc-job").value || $("rel-job").value || "").trim();
}
function ccFrame() {
  const n = Number($("cc-frame").value || 0);
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : 0;
}
function scopeVectorTarget(r, g, b) {
  // Same Cb/Cr projection as amvfx.effects.scopes, so the
  // R/G/B/C/M/Y targets sit where those colours really plot.
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return { x: Math.min(1, Math.max(0,
             0.5 + (b - lum) * 0.564)),
           y: 1 - Math.min(1, Math.max(0,
             0.5 + (r - lum) * 0.713)) };
}
function scopePanels(layout, mode) {
  // Bundle 15 layouts: 2-up is the classic waveform+vectorscope
  // pair, 4-up shows every scope; single keeps the mode picker.
  if (layout === "2up") return ["waveform", "vectorscope"];
  if (layout === "4up")
    return ["histogram", "waveform", "parade", "vectorscope"];
  return [mode || "histogram"];
}
function scopeSkinToneEnd(cx, cy, r) {
  // Skin tones of every depth plot along one vectorscope line
  // (the I/Q skin-tone line). Direction derived from a mid skin
  // colour through the same Cb/Cr projection as the targets, so
  // the line sits where skin really plots in THIS scope.
  const t = scopeVectorTarget(0.76, 0.57, 0.45);
  const dx = t.x - 0.5, dy = t.y - 0.5;
  const len = Math.hypot(dx, dy) || 1;
  return { x: cx + dx / len * r, y: cy + dy / len * r };
}
function clippingText(clipping, gamut) {
  if (!clipping) return "";
  const fmt = (v) => (Math.round(v * 10) / 10).toFixed(1) + "%";
  const warn = clipping.shadow_pct >= 1 ||
    clipping.highlight_pct >= 1 ||
    (gamut && gamut.edge_pct >= 1);
  let text = (warn ? "⚠ Clipping: " : "Clipping: ") +
    `shadows ${fmt(clipping.shadow_pct)} · ` +
    `highlights ${fmt(clipping.highlight_pct)}` +
    " of sampled pixels crushed/blown (outer 1/255 step).";
  if (gamut)
    text += ` Gamut edge: ${fmt(gamut.edge_pct)} saturated ` +
      "pixels on the sRGB rail (R/G/B " +
      gamut.per_channel_pct.map(fmt).join("/") +
      ") — hue can shift there; Soft clip rolls it off.";
  return text;
}
function drawScopeGraticule(ctx, W, H, mode, ox, oy, skinTone) {
  // Reference grid over the data: quarter stops with labels,
  // so a scope reading is a measurement, not a vibe. ox/oy let
  // 2-up/4-up panels share one canvas (bundle 15).
  ox = ox || 0; oy = oy || 0;
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.fillStyle = "rgba(255,255,255,0.6)";
  ctx.lineWidth = 1;
  ctx.font = "9px system-ui, sans-serif";
  const line = (x0, y0, x1, y1) => {
    ctx.beginPath(); ctx.moveTo(ox + x0, oy + y0);
    ctx.lineTo(ox + x1, oy + y1); ctx.stroke();
  };
  if (mode === "histogram") {
    ctx.textAlign = "center";
    for (const [f, label] of [[0, "0"], [0.25, "64"],
        [0.5, "128"], [0.75, "191"], [1, "255"]]) {
      const x = Math.min(W - 1, Math.max(0, f * W));
      line(x, 0, x, H - 11);
      ctx.fillText(label,
        ox + Math.min(W - 12, Math.max(12, f * W)), oy + H - 2);
    }
  } else if (mode === "waveform" || mode === "parade" ||
             mode === "gamut") {
    ctx.textAlign = "left";
    for (const f of [0, 0.25, 0.5, 0.75, 1]) {
      const y = Math.min(H - 1, Math.max(0, (1 - f) * H));
      line(0, y, W, y);
      ctx.fillText(String(Math.round(f * 100)), ox + 3,
        oy + Math.min(H - 2, Math.max(9, y - 2)));
    }
    if (mode === "parade") {
      ctx.textAlign = "center";
      ["R", "G", "B"].forEach((label, i) => {
        if (i) line(i * W / 3, 0, i * W / 3, H);
        ctx.fillText(label, ox + (i + 0.5) * W / 3, oy + 10);
      });
    } else line(W / 2, 0, W / 2, H);
  } else if (mode === "vectorscope") {
    const cx = W / 2, cy = H / 2;
    for (const f of [0.25, 0.5, 0.75, 1]) {
      ctx.beginPath();
      ctx.arc(ox + cx, oy + cy, H * 0.42 * f, 0, Math.PI * 2);
      ctx.stroke();
    }
    line(cx - H * 0.42, cy, cx + H * 0.42, cy);
    line(cx, cy - H * 0.42, cx, cy + H * 0.42);
    if (skinTone) {
      const end = scopeSkinToneEnd(cx, cy, H * 0.42);
      ctx.save();
      ctx.strokeStyle = "rgba(255,180,120,0.9)";
      ctx.setLineDash([4, 3]);
      line(cx, cy, end.x, end.y);
      ctx.setLineDash([]);
      ctx.fillStyle = "rgba(255,180,120,0.95)";
      ctx.textAlign = "center";
      ctx.fillText("skin", ox + end.x, oy + end.y - 4);
      ctx.restore();
    }
    ctx.textAlign = "center";
    const targets = [["R", 1, 0, 0], ["G", 0, 1, 0],
      ["B", 0, 0, 1], ["C", 0, 1, 1], ["M", 1, 0, 1],
      ["Y", 1, 1, 0]];
    for (const [label, r, g, b] of targets) {
      const t = scopeVectorTarget(r, g, b);
      const x = cx + (t.x - 0.5) * H * 0.84;
      const y = cy + (t.y - 0.5) * H * 0.84;
      ctx.strokeRect(ox + x - 4, oy + y - 4, 8, 8);
      ctx.fillText(label, ox + x, oy + y - 7);
    }
  }
  ctx.restore();
}
function drawScopePanel(ctx, ox, oy, W, H, scopes, mode,
                        skinTone) {
  ctx.fillStyle = "#101018"; ctx.fillRect(ox, oy, W, H);
  if (scopes) {
    const bins = scopes.bins || 64;
    const density = (grid, x0, w, colour) => {
      let max = 1;
      grid.forEach((row) => row.forEach((v) => {
        max = Math.max(max, v); }));
      ctx.fillStyle = colour;
      grid.forEach((row, y) => row.forEach((v, x) => {
        if (!v) return;
        ctx.globalAlpha = Math.min(1, v / max * 2);
        ctx.fillRect(ox + x0 + x * w / row.length,
                     oy + y * H / bins,
                     Math.ceil(w / row.length),
                     Math.ceil(H / bins));
      }));
      ctx.globalAlpha = 1;
    };
    if (mode === "histogram") {
      const colours = ["#ff5566", "#55ff88", "#5599ff"];
      scopes.histogram.forEach((counts, ch) => {
        const max = Math.max(...counts, 1);
        ctx.fillStyle = colours[ch]; ctx.globalAlpha = 0.65;
        counts.forEach((c, i) => {
          const h = c / max * H;
          ctx.fillRect(ox + i * W / bins, oy + H - h,
                       Math.ceil(W / bins), h);
        });
      });
      ctx.globalAlpha = 1;
    } else if (mode === "waveform") {
      density(scopes.waveform, 0, W, "#cfe8ff");
    } else if (mode === "parade") {
      const colours = ["#ff8899", "#88ffaa", "#88bbff"];
      scopes.parade.forEach((grid, ch) =>
        density(grid, ch * W / 3, W / 3, colours[ch]));
    } else if (mode === "vectorscope") {
      density(scopes.vectorscope, W / 2 - H / 2, H, "#ffe9a8");
    } else if (mode === "gamut") {
      // Per-column share of gamut-edge pixels (engine-measured,
      // aligned with waveform columns): a column-height bar in
      // warning magenta where saturated colour rails.
      const gamut = scopes.gamut;
      if (gamut && gamut.density) {
        const colH = Math.max(1, gamut.column_height || 1);
        ctx.fillStyle = "#ff44cc";
        gamut.density.forEach((count, i) => {
          if (!count) return;
          const h = Math.max(2, count / colH * H);
          ctx.fillRect(ox + i * W / gamut.density.length,
                       oy + H - h,
                       Math.ceil(W / gamut.density.length), h);
        });
      }
    }
    // Clipping edge markers: a red tick at the crushed/blown
    // edge of level scopes when the engine measured clipping.
    const clip = scopes.clipping;
    if (clip && mode !== "vectorscope") {
      ctx.fillStyle = "#ff4455";
      if (clip.shadow_pct > 0) {
        if (mode === "histogram")
          ctx.fillRect(ox, oy, 3, 10);
        else ctx.fillRect(ox, oy + H - 3, 14, 3);
      }
      if (clip.highlight_pct > 0) {
        if (mode === "histogram")
          ctx.fillRect(ox + W - 3, oy, 3, 10);
        else ctx.fillRect(ox, oy, 14, 3);
      }
    }
  }
  drawScopeGraticule(ctx, W, H, mode, ox, oy, skinTone);
  ctx.save();
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.strokeRect(ox + 0.5, oy + 0.5, W - 1, H - 1);
  ctx.restore();
}
function drawScopes(canvas, scopes, mode, opts) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const layout = (opts && opts.layout) || "single";
  const skinTone = !!(opts && opts.skinTone);
  const panels = scopePanels(layout, mode);
  const cols = panels.length === 1 ? 1 : 2;
  const rows = Math.ceil(panels.length / cols);
  const labels = { histogram: "Histogram", waveform: "Waveform",
    parade: "Parade", vectorscope: "Vectorscope",
    gamut: "Gamut warning" };
  panels.forEach((panelMode, i) => {
    const ox = (i % cols) * W / cols;
    const oy = Math.floor(i / cols) * H / rows;
    drawScopePanel(ctx, ox, oy, W / cols, H / rows, scopes,
                   panelMode, skinTone);
    if (panels.length > 1) {
      ctx.save();
      ctx.fillStyle = "rgba(255,255,255,0.75)";
      ctx.font = "10px system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(labels[panelMode], ox + 6, oy + 13);
      ctx.restore();
    }
  });
}
function ccDrawScopes() {
  const canvas = $("cc-scopes");
  if (!canvas) return;
  const source = $("cc-scope-source").value;
  const layout = ($("cc-scope-layout") || {}).value || "single";
  const skinTone = !!($("cc-scope-skin") || {}).checked;
  // 4-up needs the height or each panel is a letterbox strip;
  // the mode picker only governs single layout.
  const wantH = layout === "4up" ? 260 : 150;
  if (canvas.height !== wantH) canvas.height = wantH;
  canvas.classList.toggle("cc-scopes-4up", layout === "4up");
  $("cc-scope-mode").disabled = layout !== "single";
  const scopes = source === "before"
    ? ccScopesBefore : ccScopesAfter;
  drawScopes(canvas, scopes, $("cc-scope-mode").value,
             { layout, skinTone });
  const clip = $("cc-clipping");
  if (clip) {
    clip.textContent = scopes
      ? clippingText(scopes.clipping, scopes.gamut) ||
        "Clipping: not measured for this frame yet."
      : "Clipping: render a preview to measure this frame.";
    clip.classList.toggle("cc-clipping-warn", !!(scopes &&
      ((scopes.clipping && (scopes.clipping.shadow_pct >= 1 ||
        scopes.clipping.highlight_pct >= 1)) ||
       (scopes.gamut && scopes.gamut.edge_pct >= 1))));
  }
}
function ccApplyCompare() {
  const mode = $("cc-compare").value;
  const before = $("cc-before"), after = $("cc-after");
  const gradeB = $("cc-grade-b");
  const split = Number($("cc-split").value || 50);
  $("cc-split").disabled =
    mode !== "split" && mode !== "grades";
  const showLabels = mode === "grades";
  for (const id of ["cc-grade-a-label", "cc-grade-b-label"]) {
    const el = $(id);
    if (el) el.hidden = !showLabels;
  }
  for (const id of ["cc-grade-swap", "cc-grade-clear"]) {
    const el = $(id);
    if (el) el.hidden = !bundle24.gradeB;
  }
  if (mode === "grades") {
    // Split two grades (bundle 24): A = live chain (left),
    // B = snapshot chain (right), same frame + quality.
    after.hidden = !after.src;
    before.hidden = true;
    if (gradeB) {
      gradeB.hidden = !gradeB.src;
      gradeB.style.clipPath =
        `inset(0 0 0 ${split}%)`;
    }
    const bLabel = $("cc-grade-b-label");
    if (bLabel) bLabel.textContent = bundle24.gradeB
      ? "B · " + bundle24.gradeB.name
      : "B · Split on a snapshot below";
    if (after.src || (gradeB && gradeB.src))
      $("cc-empty").hidden = true;
    return;
  }
  if (gradeB) gradeB.hidden = true;
  if (!after.src && !before.src) return;
  if (mode !== "after" && !before.src) {
    // No before frame rendered yet: showing the empty <img>
    // painted a broken-image box over the preview.
    after.hidden = false; before.hidden = true;
    $("cc-split").disabled = true;
    return;
  }
  after.hidden = mode === "before";
  before.hidden = mode === "after";
  before.style.clipPath = mode === "split"
    ? `inset(0 ${100 - split}% 0 0)` : "";
  $("cc-empty").hidden = true;
}
function scheduleCcPreview() {
  ccNoteEdit();  // undo/redo capture (bundle 9)
  if (typeof queueCcDraftAutosave === "function")
    queueCcDraftAutosave();  // named draft autosave (bundle 13)
  clearTimeout(ccPreviewTimer);
  ccPreviewTimer = setTimeout(runCcPreview, 300);
}
// Preview request coalescing + cache (bundle 6): slider drags used
// to fire overlapping /api/effects/apply renders whose results
// were then dropped by sequence number -- the engine still did
// the work. Now: an identical stack+job+frame paints from cache,
// a request already in flight absorbs identical asks, and edits
// during a render queue exactly ONE follow-up with the latest
// stack instead of a request per edit. Pure key/LRU helpers are
// node-tested; the cache is keyed by the full stack, so any edit
// misses and re-renders truthfully.
function ccPreviewKey(job, frame, stack, quality) {
  return JSON.stringify({ job: job || "", frame: frame || 0,
                          stack: stack || [],
                          quality: quality || "" });
}
function ccCachePut(cache, key, value, cap) {
  cache.delete(key);
  cache.set(key, value);
  while (cache.size > (cap || 24))
    cache.delete(cache.keys().next().value);
  return cache;
}
const ccPreviewCache = new Map();
let ccPreviewInFlight = null;  // {key} of the running render
let ccPreviewQueued = false;   // a newer stack waits behind it
async function ccPaintPreview(r) {
  const stamp = "&t=" + Date.now();
  $("cc-after").src = await fileUrl(r.path) + stamp;
  if (r.before_path)
    $("cc-before").src = await fileUrl(r.before_path) + stamp;
  ccScopesAfter = r.scopes || null;
  ccScopesBefore = r.before_scopes || null;
  ccApplyCompare();
  ccDrawScopes();
  ccSyncWindowOverlay();
  ccStatus((r.notes || []).join(" · ") ||
    `Preview rendered — ${ccStack.length} layer(s), ` +
    "pass-aware, on your frame.");
}
async function runCcPreview() {
  const job = ccJob();
  if (!job) {
    ccStatus("Pick a job folder first — preview renders the " +
      "layer chain on its frame, pass-aware.");
    return;
  }
  const stack = ccSerializeStack();
  const key = ccPreviewKey(job, ccFrame(), stack,
                           previewQuality());
  const cached = ccPreviewCache.get(key);
  if (cached) {
    ccCachePut(ccPreviewCache, key, cached);  // LRU touch
    ++ccPreviewSeq;
    await ccPaintPreview(cached);
    if (typeof ccRenderGradeB === "function")
      ccRenderGradeB();
    return;
  }
  if (ccPreviewInFlight) {
    // Same render already running: it will paint this exact
    // stack. Different stack: queue one latest-only follow-up.
    if (ccPreviewInFlight.key !== key) ccPreviewQueued = true;
    return;
  }
  const seq = ++ccPreviewSeq;
  ccPreviewInFlight = { key };
  ccStatus("Rendering layer chain…");
  let r;
  try {
    r = await api("POST", "/api/effects/apply", {
      job_dir: job, frame: ccFrame(), stack,
      preview_width: previewWidthFor(false),
    }).catch((e) => ({ error: e.message }));
  } finally {
    ccPreviewInFlight = null;
  }
  const queued = ccPreviewQueued;
  ccPreviewQueued = false;
  if (r && !r.error && r.path)
    ccCachePut(ccPreviewCache, key, r);
  if (queued) { runCcPreview(); return; }  // latest stack wins
  if (seq !== ccPreviewSeq) return; // a newer edit won
  if (!r || r.error) {
    ccStatus("Error: " + ((r && r.error) || "preview failed"));
    return;
  }
  await ccPaintPreview(r);
  if (typeof ccRenderGradeB === "function") ccRenderGradeB();
}
function ccRenderAll() {
  ccRenderTools();
  ccRenderLooks();
  ccRenderChain();
  ccRenderInspector();
}
function ccSelectLayer(uid) {
  // Selection only: update card state + inspector in place.
  // Rebuilding the chain here replaced the strength slider /
  // blend select under the user's pointer mid-drag.
  ccSelected = uid;
  document.querySelectorAll(".cc-layer, .cc-node")
    .forEach((card) => {
    const on = card.dataset.uid === uid;
    card.classList.toggle("selected", on);
    const name = card.querySelector(
      ".cc-layer-name, .cc-node-name");
    if (name) {
      if (on) name.setAttribute("aria-current", "true");
      else name.removeAttribute("aria-current");
    }
  });
  ccRenderInspector();
  ccSyncWindowOverlay();
}
function ccDeleteLayer(uid) {
  const found = ccFindLayer(uid);
  if (!found) return false;
  if (found.layer.locked) {
    ccStatus("That layer is locked — unlock it to delete.");
    return false;
  }
  const [gone] = found.parent.splice(found.index, 1);
  if (ccSelected === uid)
    ccSelected = found.parent.length
      ? found.parent[Math.min(found.index,
          found.parent.length - 1)].uid
      : (ccStack.length ? ccStack[0].uid : "");
  ccRenderChain(); ccRenderInspector();
  scheduleCcPreview();
  ccStatus(`Deleted layer “${gone.name}”.`);
  return true;
}
function ccDuplicateLayer(uid) {
  const found = ccFindLayer(uid);
  if (!found) return false;
  const copy = ccNormalizeLayer(
    ccSerializeLayer(found.layer));
  ccFreshUids(copy);
  copy.name = found.layer.name + " copy";
  copy.locked = false;
  found.parent.splice(found.index + 1, 0, copy);
  ccSelected = copy.uid;
  ccRenderChain(); ccRenderInspector();
  scheduleCcPreview();
  ccStatus(`Duplicated layer as “${copy.name}”.`);
  return true;
}
function ccToggleLayer(uid) {
  const layer = (ccFindLayer(uid) || {}).layer;
  if (!layer) return false;
  layer.enabled = !layer.enabled;
  ccRenderChain(); ccRenderInspector();
  scheduleCcPreview();
  ccStatus(`Layer “${layer.name}” ${layer.enabled
    ? "enabled" : "bypassed"}.`);
  return true;
}
function ccAddLayer(effectId, atIndex) {
  const layer = ccNewLayer(effectId);
  if (!layer) return;
  if (atIndex !== undefined && atIndex >= 0 &&
      atIndex <= ccStack.length) {
    ccStack.splice(atIndex, 0, layer);
  } else {
    // Adding while a group (or a layer inside one) is
    // selected puts the new layer in that folder.
    const found = ccFindLayer(ccSelected);
    if (found && ccIsGroup(found.layer))
      found.layer.children.push(layer);
    else if (found && found.group)
      found.parent.splice(found.index + 1, 0, layer);
    else ccStack.push(layer);
  }
  ccSelected = layer.uid;
  ccRenderChain();
  ccRenderInspector();
  scheduleCcPreview();
  if (typeof ccNoteToolUsed === "function")
    ccNoteToolUsed(effectId);
}
// ---- Group layers + grade clipboard (bundle 17) ----
function ccGroupSelected() {
  const found = ccFindLayer(ccSelected);
  if (!found) {
    ccStatus("Select a layer to group first.");
    return false;
  }
  if (ccIsGroup(found.layer)) {
    ccStatus(`“${found.layer.name}” is already a group — ` +
      "drag layers onto it, or add tools while it is " +
      "selected.");
    return false;
  }
  if (found.layer.locked) {
    ccStatus("That layer is locked — unlock it to group.");
    return false;
  }
  const group = {
    uid: "cc" + (++ccUid) + "-" + Date.now().toString(36),
    group: true, effect_id: null, name: "Group",
    enabled: true, opacity: 1, blend: "normal",
    target: "frame", locked: false, collapsed: false,
    children: [found.layer],
  };
  found.parent.splice(found.index, 1, group);
  ccSelected = group.uid;
  ccRenderChain(); ccRenderInspector(); scheduleCcPreview();
  ccStatus(`Grouped “${found.layer.name}” into a folder — ` +
    "drag more layers onto it, rename it in the inspector, " +
    "bypass or strengthen the whole folder at once.");
  return true;
}
function ccUngroupSelected() {
  const found = ccFindLayer(ccSelected);
  if (!found || !ccIsGroup(found.layer)) {
    ccStatus("Select a group to ungroup.");
    return false;
  }
  if (found.layer.locked) {
    ccStatus("That group is locked — unlock it to ungroup.");
    return false;
  }
  const children = found.layer.children;
  found.parent.splice(found.index, 1, ...children);
  ccSelected = children.length ? children[0].uid : "";
  ccRenderChain(); ccRenderInspector(); scheduleCcPreview();
  ccStatus(`Ungrouped “${found.layer.name}” — ` +
    `${children.length} layer(s) back in the chain.`);
  return true;
}
function ccMoveLayerIntoGroup(uid, groupUid) {
  const found = ccFindLayer(uid);
  const target = ccFindLayer(groupUid);
  if (!found || !target || !ccIsGroup(target.layer) ||
      uid === groupUid) return false;
  if (found.layer.locked || target.layer.locked) {
    ccStatus("Locked layers/groups cannot be regrouped — " +
      "unlock first.");
    return false;
  }
  // Refuse moving a group into its own descendant.
  if (ccIsGroup(found.layer) &&
      ccFindLayer(groupUid, found.layer.children)) {
    ccStatus("A group cannot move inside itself.");
    return false;
  }
  found.parent.splice(found.index, 1);
  target.layer.children.push(found.layer);
  target.layer.collapsed = false;
  ccSelected = found.layer.uid;
  ccRenderChain(); ccRenderInspector(); scheduleCcPreview();
  ccStatus(`Moved “${found.layer.name}” into group ` +
    `“${target.layer.name}”.`);
  return true;
}
function ccRemoveFromGroup(uid) {
  const found = ccFindLayer(uid);
  if (!found || !found.group) return false;
  if (found.layer.locked) {
    ccStatus("That layer is locked — unlock it first.");
    return false;
  }
  const groupAt = ccStack.indexOf(found.group);
  found.parent.splice(found.index, 1);
  ccStack.splice(groupAt + 1, 0, found.layer);
  ccSelected = found.layer.uid;
  ccRenderChain(); ccRenderInspector(); scheduleCcPreview();
  ccStatus(`Moved “${found.layer.name}” out of group ` +
    `“${found.group.name}”.`);
  return true;
}
const CC_GRADE_CLIPBOARD_KEY = "amvfx-grade-clipboard";
function ccGradePayload() {
  return { kind: "amvfx-grade", version: 1,
           source_job: ccJob(),
           copied_at: new Date().toISOString(),
           layers: ccSerializeStack() };
}
async function ccCopyGrade() {
  if (!ccStack.length) {
    ccStatus("Chain is empty — nothing to copy.");
    return false;
  }
  const payload = ccGradePayload();
  const text = JSON.stringify(payload);
  try { localStorage.setItem(CC_GRADE_CLIPBOARD_KEY, text); }
  catch (e) { /* session copy below still works */ }
  ccGradeClipboard = payload;
  let system = false;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      system = true;
    } catch (e) { /* in-app clipboard still holds it */ }
  }
  const count = ccEffectLayers().length;
  ccStatus(`Copied grade (${count} layer(s)` +
    (payload.source_job
      ? ` from ${payload.source_job}` : "") +
    ") — switch jobs and Paste grade to apply it there" +
    (system ? " (also on the system clipboard)." : "."));
  return true;
}
let ccGradeClipboard = null;
function ccParseGradePayload(text) {
  try {
    const data = typeof text === "string"
      ? JSON.parse(text) : text;
    if (data && data.kind === "amvfx-grade" &&
        Array.isArray(data.layers)) return data;
  } catch (e) { /* not a grade */ }
  return null;
}
async function ccPasteGrade(replace) {
  let payload = ccGradeClipboard;
  if (!payload) {
    try {
      payload = ccParseGradePayload(
        localStorage.getItem(CC_GRADE_CLIPBOARD_KEY));
    } catch (e) { payload = null; }
  }
  if (!payload && navigator.clipboard &&
      navigator.clipboard.readText) {
    try {
      payload = ccParseGradePayload(
        await navigator.clipboard.readText());
    } catch (e) { payload = null; }
  }
  if (!payload || !payload.layers.length) {
    ccStatus("No copied grade yet — Copy grade on the job " +
      "whose look you want, then Paste grade here.");
    return false;
  }
  const layers = payload.layers.map(ccNormalizeLayer)
    .filter(Boolean);
  const dropped = payload.layers.length - layers.length;
  layers.forEach(ccFreshUids);
  layers.forEach((l) => { l.locked = false; });
  if (replace) {
    if (!ccConfirmReplaceLocked("Pasting this grade"))
      return false;
    ccStack = layers;
  } else {
    ccStack = ccStack.concat(layers);
  }
  ccSelected = layers.length ? layers[0].uid : ccSelected;
  ccRenderChain(); ccRenderInspector(); scheduleCcPreview();
  ccStatus(`${replace ? "Replaced chain with" : "Pasted"} ` +
    `grade from ${payload.source_job || "another job"} — ` +
    `${ccEffectLayers(layers).length} layer(s)` +
    (dropped ? `, ${dropped} unknown layer(s) skipped` : "") +
    ".");
  return true;
}
// ---- Tools grid (registry grouped by category) ----
function ccRenderTools() {
  const grid = $("cc-tool-grid");
  if (!grid) return;
  const focusKey = captureFocusKey(grid);
  const q = ($("cc-tool-search").value || "").toLowerCase();
  $("cc-tool-count").textContent = ccRegistry.length
    ? `${ccRegistry.length} effects · ` +
      `${ccRegistry.reduce((n, e) =>
        n + Object.keys(e.params || {}).length, 0)} settings`
    : "";
  grid.innerHTML = "";
  // Favourites + Recent pin above the categories (bundle 22);
  // a search filters them like everything else, and ids the
  // registry no longer knows render nothing.
  const toolMatches = (desc) => !q ||
    (desc.label + " " + desc.id + " " + desc.stage)
      .toLowerCase().includes(q);
  for (const [title, ids] of
       [["★ Favourites", ccToolFavourites],
        ["Recent", ccToolRecents]]) {
    const tools = ids
      .map((id) => ccRegistry.find((e) => e.id === id))
      .filter((desc) => desc && toolMatches(desc));
    if (!tools.length) continue;
    const group = document.createElement("details");
    group.className = "cc-tool-group cc-tool-pinned";
    group.open = true;
    group.innerHTML = `<summary>${esc(title)} ` +
      `<span class="cc-count">${tools.length}</span></summary>`;
    const body = document.createElement("div");
    body.className = "cc-tool-items";
    for (const desc of tools) body.appendChild(ccToolRow(desc));
    group.appendChild(body);
    grid.appendChild(group);
  }
  let ccFirstCat = true;
  for (const cat of ccCategories) {
    const tools = ccRegistry.filter((e) => e.category === cat &&
      (!q || (e.label + " " + e.id + " " + e.stage)
        .toLowerCase().includes(q)));
    if (!tools.length) continue;
    const group = document.createElement("details");
    group.className = "cc-tool-group";
    group.open = !!q || ccFirstCat; ccFirstCat = false;
    group.innerHTML = `<summary>${esc(cat)} ` +
      `<span class="cc-count">${tools.length}</span></summary>`;
    const body = document.createElement("div");
    body.className = "cc-tool-items";
    for (const desc of tools)
      body.appendChild(ccToolRow(desc));
    group.appendChild(body);
    grid.appendChild(group);
  }
  if (!grid.children.length)
    grid.innerHTML = "<p class='hint'>No effects match that search.</p>";
  // Saved collapse states apply to the full browser; a search
  // keeps its matches open instead of hiding them collapsed.
  if (!q && typeof restorePanelStates === "function")
    restorePanelStates(grid);
  restoreFocusKey(grid, focusKey);
}
// ---- Looks browser (stack presets + AMV Looks) ----
function ccLookLayers(look) {
  // Map an AMV Look's core grade onto compound layers. Spatial
  // fields with no layer equivalent are reported, never faked.
  const layers = [];
  const add = (id, params, name) => {
    const layer = ccNewLayer(id, params, name);
    if (layer) layers.push(layer);
  };
  const num = (k, d) => typeof look[k] === "number" ? look[k] : d;
  add("colour.balance",
    { temperature: num("temperature", 0), tint: 0,
      saturation: num("saturation", 1), vibrance: 0, hue_shift: 0 },
    look.name + " · balance");
  add("colour.exposure",
    { exposure: num("gain", 1), contrast: num("contrast", 1),
      offset: 0 }, look.name + " · exposure");
  const lift = num("lift", 0), gamma = num("gamma", 1);
  add("colour.lift_gamma_gain",
    { lift_r: lift, lift_g: lift, lift_b: lift,
      gamma_r: gamma, gamma_g: gamma, gamma_b: gamma,
      gain_r: 1, gain_g: 1, gain_b: 1,
      offset_r: 0, offset_g: 0, offset_b: 0 },
    look.name + " · lift/gamma");
  if (num("glow", 0) > 0)
    add("fx.bloom", { strength: num("glow", 0) },
        look.name + " · glow");
  if (num("vignette", 0) > 0)
    add("fx.vignette", { strength: num("vignette", 0) },
        look.name + " · vignette");
  if (num("grain", 0) > 0)
    add("fx.grain", { amount: num("grain", 0) },
        look.name + " · grain");
  if (num("halation", 0) > 0)
    add("fx.halation", { strength: num("halation", 0) },
        look.name + " · halation");
  if (num("aberration", 0) > 0)
    add("fx.chromatic_aberration",
        { amount: num("aberration", 0) },
        look.name + " · aberration");
  if (num("diffusion", 0) > 0)
    add("fx.diffusion", { strength: num("diffusion", 0) },
        look.name + " · diffusion");
  if (num("sharpen", 0) > 0)
    add("fx.detail", { sharpen: num("sharpen", 0) },
        look.name + " · sharpen");
  const mapped = new Set(["name", "custom", "temperature",
    "saturation", "gain", "contrast", "lift", "gamma", "glow",
    "vignette", "grain", "halation", "aberration", "diffusion",
    "sharpen"]);
  const unmapped = Object.entries(look)
    .filter(([k, v]) => !mapped.has(k) &&
      typeof v === "number" && v !== 0)
    .map(([k]) => k);
  return { layers, unmapped };
}
function ccConfirmReplaceLocked(what) {
  const countLocked = (list) => list.reduce((n, l) =>
    n + (l.locked ? 1 : 0) +
    (ccIsGroup(l) ? countLocked(l.children) : 0), 0);
  const locked = countLocked(ccStack);
  if (!locked) return true;
  return confirm(`${what} replaces the whole chain, including ` +
    `${locked} locked layer(s). Continue?`);
}
function ccApplyStackEntries(entries, label, append) {
  if (!append && !ccConfirmReplaceLocked(label)) {
    ccStatus(`Kept the current chain — ${label} not loaded.`);
    return false;
  }
  const layers = (entries || []).map(ccNormalizeLayer)
    .filter(Boolean);
  // Saved entries keep their uids, so appending the same preset
  // twice (or loading then appending) produced duplicate uids
  // the engine refuses ("duplicate stack uid") — preview, save
  // and export all failed on a chain the UI had just built.
  const seen = new Set();
  const collect = (list) => list.forEach((l) => {
    seen.add(l.uid);
    if (ccIsGroup(l)) collect(l.children);
  });
  if (append) collect(ccStack);
  const dedupe = (list) => list.forEach((layer) => {
    if (seen.has(layer.uid))
      layer.uid = "cc" + (++ccUid) + "-" +
        Date.now().toString(36);
    seen.add(layer.uid);
    if (ccIsGroup(layer)) dedupe(layer.children);
  });
  dedupe(layers);
  ccStack = append ? ccStack.concat(layers) : layers;
  ccSelected = layers.length ? layers[0].uid : "";
  ccRenderChain();
  ccRenderInspector();
  scheduleCcPreview();
  ccStatus(`${append ? "Appended" : "Loaded"} ${label} — ` +
    `${layers.length} layer(s) in the chain.`);
  return true;
}
function ccRenderLooks() {
  const cats = $("cc-look-cats"), list = $("cc-look-list");
  if (!cats || !list) return;
  const host = cats.closest(".cc-looks") || cats;
  const focusKey = captureFocusKey(host);
  const starterCats = [...new Set(
    Object.values(ccPresetCategories))];
  const catNames = ["All", "Stack presets", ...starterCats,
    "AMV Looks", "Custom looks"];
  mblBrowserChips(cats, catNames, ccLookCat, (cat) => {
    ccLookCat = cat; ccRenderLooks();
  }, { chipClass: "cc-chip", focusPrefix: "lookcat:" });
  const q = ($("cc-look-search").value || "").toLowerCase();
  list.innerHTML = "";
  const card = (title, sub, thumb, onClick, onAppend) => {
    list.appendChild(mblBrowserCard({
      title, sub, thumb: thumb || "",
      noThumbText: thumb ? "" : "No thumbnail yet — " +
        "use “Thumbnails on my frame”",
      focusKey: "look:" + sub + ":" + title,
      appendFocusKey: "lookappend:" + sub + ":" + title,
      ariaLabel: `Apply ${title} (${sub}) — replaces the ` +
        "layer chain",
      onClick, onAppend }));
  };
  if (ccLookCat === "All" || ccLookCat === "Stack presets" ||
      starterCats.includes(ccLookCat)) {
    for (const [name, stack] of Object.entries(ccPresets)) {
      if (starterCats.includes(ccLookCat) &&
          ccPresetCategories[name] !== ccLookCat) continue;
      if (q && !name.toLowerCase().includes(q)) continue;
      const cat = ccPresetCategories[name];
      card(name, (cat ? `Starter look · ${cat} · `
                      : "Stack preset · ") +
        `${(stack || []).length} layers`,
        ccPresetThumbs[name],
        () => { ccSelectedPreset = name;
                $("cc-preset-name").value = name;
                ccApplyStackEntries(stack, `preset “${esc(name)}”`,
                                    false); },
        () => ccApplyStackEntries(stack, `preset “${esc(name)}”`, true));
    }
  }
  if (ccLookCat !== "Stack presets" &&
      !starterCats.includes(ccLookCat)) {
    for (const look of ccLooks) {
      if (ccLookCat === "Custom looks" && !look.custom) continue;
      if (q && !String(look.name).toLowerCase().includes(q))
        continue;
      const apply = (append) => {
        if (!append &&
            !ccConfirmReplaceLocked(`Look “${look.name}”`)) {
          ccStatus("Kept the current chain — look not applied.");
          return;
        }
        const { layers, unmapped } = ccLookLayers(look);
        ccStack = append ? ccStack.concat(layers) : layers;
        ccSelected = layers.length ? layers[0].uid : "";
        ccRenderChain(); ccRenderInspector();
        scheduleCcPreview();
        ccStatus(`Look “${look.name}” mapped to ` +
          `${layers.length} layer(s)` +
          (unmapped.length
            ? `; spatial fields not mapped to layers: ` +
              `${unmapped.join(", ")} (full look stays in ` +
              "Stage & Looks)." : "."));
      };
      card(look.name,
        (look.custom ? "Custom look" : "AMV Look") +
          " · core grade as layers",
        ccLookThumbs[look.name],
        () => apply(false), () => apply(true));
    }
  }
  if (!list.children.length)
    list.innerHTML = "<p class='hint'>Nothing matches — clear " +
      "the search or pick another category.</p>";
  restoreFocusKey(host, focusKey);
}
async function ccRenderThumbs() {
  const job = ccJob();
  if (!job) {
    ccStatus("Pick a job folder first — thumbnails render on " +
      "your frame.");
    return;
  }
  ccStatus("Rendering look thumbnails on your frame…");
  const r = await api("POST", "/api/looks/previews",
    { image: job, frame: ccFrame() })
    .catch((e) => ({ error: e.message }));
  if (r && !r.error) {
    for (const p of r.previews || [])
      ccLookThumbs[p.name] = await fileUrl(p.path);
  }
  let presetCount = 0;
  for (const [name, stack] of Object.entries(ccPresets)) {
    const a = await api("POST", "/api/effects/apply",
      { job_dir: job, frame: ccFrame(), stack })
      .catch(() => null);
    if (a && !a.error && a.path) {
      ccPresetThumbs[name] = await fileUrl(a.path);
      presetCount++;
    }
  }
  ccRenderLooks();
  ccStatus(r && r.error
    ? "Look thumbnails failed: " + r.error
    : `Thumbnails rendered on your frame (${presetCount} ` +
      "starter look / stack preset(s) included).");
}
// ---- Layer chain (bottom, execution order) ----
function ccMoveLayer(uid, delta) {
  const found = ccFindLayer(uid);
  if (!found) return;
  const idx = found.index;
  const to = idx + delta;
  if (to < 0 || to >= found.parent.length) return;
  if (found.layer.locked) {
    ccStatus("That layer is locked — unlock it to reorder.");
    return;
  }
  [found.parent[idx], found.parent[to]] =
    [found.parent[to], found.parent[idx]];
  ccRenderChain();
  scheduleCcPreview();
}
function ccGroupMatchesFilter(layer) {
  if (ccStageFilter === "All") return true;
  return ccEffectLayers(layer.children).some((child) =>
    (ccDescriptor(child.effect_id) || {}).stage ===
      ccStageFilter);
}
function ccRenderGroupCard(layer, idx) {
  if (!ccGroupMatchesFilter(layer)) return null;
  const cardEl = document.createElement("div");
  cardEl.className = "cc-layer cc-group" +
    (layer.uid === ccSelected ? " selected" : "") +
    (layer.enabled ? "" : " bypassed") +
    (layer.locked ? " locked" : "");
  cardEl.draggable = !layer.locked;
  cardEl.dataset.uid = layer.uid;
  cardEl.setAttribute("role", "listitem");
  const childCount = ccEffectLayers(layer.children).length;
  cardEl.setAttribute("aria-label",
    `Group ${idx + 1} of ${ccStack.length}: ${layer.name}, ` +
    `${childCount} layer(s), ` +
    `${layer.enabled ? "on" : "bypassed"}` +
    `${layer.locked ? ", locked" : ""}` +
    `${layer.uid === ccSelected ? ", selected" : ""}`);
  cardEl.innerHTML =
    `<span class="cc-layer-stripe cc-stage-group"></span>` +
    `<div class="cc-layer-head">` +
    `<span class="cc-drag" title="Drag to reorder" ` +
    `aria-hidden="true">⠿</span>` +
    `<button type="button" class="cc-layer-name" ` +
    `data-focus-key="${esc(layer.uid)}:name"` +
    (layer.uid === ccSelected
      ? ` aria-current="true"` : "") +
    ` aria-label="Select group ${idx + 1}: ` +
    `${esc(layer.name)}">📁 ${idx + 1}. ` +
    `${esc(layer.name)}</button>` +
    `<button type="button" class="cc-group-collapse" ` +
    `data-focus-key="${esc(layer.uid)}:collapse" ` +
    `aria-expanded="${!layer.collapsed}" ` +
    `aria-label="${layer.collapsed ? "Expand" : "Collapse"} ` +
    `group ${esc(layer.name)}">` +
    `${layer.collapsed ? "▸" : "▾"}</button></div>` +
    `<div class="cc-layer-meta">` +
    `<span class="pill">Group · ${childCount} layer(s)</span>` +
    `<span class="pill">drop layers here</span></div>` +
    `<div class="cc-layer-row">` +
    `<label class="check"><input type="checkbox" ` +
    `class="cc-bypass" data-focus-key="${esc(layer.uid)}:bypass" ` +
    `aria-label="Enable group ${esc(layer.name)}" ` +
    `${layer.enabled ? "checked" : ""}> On</label>` +
    `<button type="button" class="cc-lock" ` +
    `data-focus-key="${esc(layer.uid)}:lock" ` +
    `aria-pressed="${layer.locked}" ` +
    `aria-label="${layer.locked ? "Unlock" : "Lock"} group ` +
    `${esc(layer.name)}" title="Lock group">` +
    `${layer.locked ? "🔒" : "🔓"}</button>` +
    `<button type="button" class="cc-up" ` +
    `data-focus-key="${esc(layer.uid)}:up" ` +
    `aria-label="Move group ${esc(layer.name)} earlier" ` +
    `title="Move earlier">←</button>` +
    `<button type="button" class="cc-down" ` +
    `data-focus-key="${esc(layer.uid)}:down" ` +
    `aria-label="Move group ${esc(layer.name)} later" ` +
    `title="Move later">→</button>` +
    `<button type="button" class="cc-dup" ` +
    `data-focus-key="${esc(layer.uid)}:dup" ` +
    `aria-label="Duplicate group ${esc(layer.name)}" ` +
    `title="Duplicate group">⧉</button>` +
    `<button type="button" class="cc-ungroup" ` +
    `data-focus-key="${esc(layer.uid)}:ungroup" ` +
    `aria-label="Ungroup ${esc(layer.name)}" ` +
    `title="Ungroup">⇤</button>` +
    `<button type="button" class="cc-del" ` +
    `data-focus-key="${esc(layer.uid)}:del" ` +
    `aria-label="Delete group ${esc(layer.name)}" ` +
    `title="Delete group">✕</button></div>` +
    `<label class="cc-strength">Strength ` +
    `<input type="range" class="cc-opacity" min="0" max="1" ` +
    `data-focus-key="${esc(layer.uid)}:opacity" ` +
    `aria-label="Strength of group ${esc(layer.name)}" ` +
    `step="0.01" value="${layer.opacity}">` +
    `<input type="number" class="cc-opacity-num" min="0" ` +
    `max="100" step="1" ` +
    `data-focus-key="${esc(layer.uid)}:opacity-num" ` +
    `aria-label="Strength percent of group ` +
    `${esc(layer.name)}" ` +
    `value="${Math.round(layer.opacity * 100)}">%` +
    `</label>` +
    `<label class="cc-blend-label">Blend ` +
    `<select class="cc-blend" ` +
    `data-focus-key="${esc(layer.uid)}:blend" ` +
    `aria-label="Blend mode of group ${esc(layer.name)}">` +
    ccBlendModes.map((m) =>
      `<option value="${esc(m)}"` +
      `${m === layer.blend ? " selected" : ""}>${esc(m)}</option>`
    ).join("") + `</select></label>`;
  if (!layer.collapsed) {
    const kids = document.createElement("div");
    kids.className = "cc-group-children";
    if (!layer.children.length)
      kids.innerHTML = "<p class='hint'>Empty group — drag " +
        "a layer onto this card, or add a tool while the " +
        "group is selected.</p>";
    layer.children.forEach((child, ci) => {
      const row = document.createElement("div");
      row.className = "cc-group-child" +
        (child.uid === ccSelected ? " selected" : "") +
        (child.enabled ? "" : " bypassed");
      row.dataset.uid = child.uid;
      const nameBtn = document.createElement("button");
      nameBtn.type = "button";
      nameBtn.className = "cc-group-child-name";
      nameBtn.dataset.focusKey = child.uid + ":name";
      nameBtn.textContent = `${ci + 1}. ` +
        (ccIsGroup(child) ? "📁 " : "") + child.name;
      nameBtn.title = "Select layer in group";
      nameBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        ccSelectLayer(child.uid);
        ccRenderChain();
      });
      const on = document.createElement("input");
      on.type = "checkbox";
      on.checked = child.enabled;
      on.dataset.focusKey = child.uid + ":bypass";
      on.setAttribute("aria-label",
        `Enable layer ${child.name}`);
      on.addEventListener("change", () => {
        child.enabled = on.checked;
        ccRenderChain(); ccRenderInspector();
        scheduleCcPreview();
      });
      const outBtn = document.createElement("button");
      outBtn.type = "button"; outBtn.textContent = "⇥";
      outBtn.title = `Move ${child.name} out of the group`;
      outBtn.setAttribute("aria-label", outBtn.title);
      outBtn.dataset.focusKey = child.uid + ":out";
      outBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        ccRemoveFromGroup(child.uid);
      });
      row.append(on, nameBtn, outBtn);
      kids.appendChild(row);
    });
    cardEl.appendChild(kids);
  }
  cardEl.addEventListener("click", () =>
    ccSelectLayer(layer.uid));
  cardEl.querySelector(".cc-bypass")
    .addEventListener("change", (e) => {
      layer.enabled = e.target.checked;
      ccRenderChain(); ccRenderInspector();
      scheduleCcPreview();
    });
  cardEl.querySelector(".cc-group-collapse")
    .addEventListener("click", (e) => {
      e.stopPropagation();
      layer.collapsed = !layer.collapsed;
      ccRenderChain();
    });
  cardEl.querySelector(".cc-lock")
    .addEventListener("click", (e) => {
      e.stopPropagation();
      layer.locked = !layer.locked;
      ccNoteEdit();
      ccRenderChain(); ccRenderInspector();
    });
  cardEl.querySelector(".cc-up").addEventListener("click",
    (e) => { e.stopPropagation();
             ccMoveLayer(layer.uid, -1); });
  cardEl.querySelector(".cc-down").addEventListener("click",
    (e) => { e.stopPropagation();
             ccMoveLayer(layer.uid, 1); });
  cardEl.querySelector(".cc-dup").addEventListener("click",
    (e) => { e.stopPropagation();
             ccDuplicateLayer(layer.uid); });
  cardEl.querySelector(".cc-ungroup")
    .addEventListener("click", (e) => {
      e.stopPropagation();
      ccSelected = layer.uid;
      ccUngroupSelected();
    });
  cardEl.querySelector(".cc-del").addEventListener("click",
    (e) => { e.stopPropagation();
             ccDeleteLayer(layer.uid); });
  const opacity = cardEl.querySelector(".cc-opacity");
  opacity.addEventListener("input", () => {
    layer.opacity = Number(opacity.value);
    const num = cardEl.querySelector(".cc-opacity-num");
    if (num) num.value = Math.round(layer.opacity * 100);
    scheduleCcPreview();
  });
  ccWireStrengthNumeric(cardEl, layer, opacity);
  opacity.addEventListener("change", ccRenderInspector);
  cardEl.querySelector(".cc-blend")
    .addEventListener("change", (e) => {
      layer.blend = e.target.value;
      ccRenderInspector(); scheduleCcPreview();
    });
  cardEl.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", JSON.stringify(
      { kind: "cc-layer", uid: layer.uid }));
    e.dataTransfer.effectAllowed = "move";
  });
  cardEl.addEventListener("dragover", (e) => {
    e.preventDefault();
    cardEl.classList.add("drop-target");
  });
  cardEl.addEventListener("dragleave", () =>
    cardEl.classList.remove("drop-target"));
  cardEl.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    cardEl.classList.remove("drop-target");
    let data = null;
    try {
      data = JSON.parse(e.dataTransfer.getData("text/plain"));
    } catch (err) { return; }
    if (!data) return;
    if (data.kind === "cc-layer" && data.uid !== layer.uid)
      ccMoveLayerIntoGroup(data.uid, layer.uid);
    else if (data.kind === "cc-tool") {
      const child = ccNewLayer(data.effect_id);
      if (child) {
        layer.children.push(child);
        layer.collapsed = false;
        ccSelected = child.uid;
        ccRenderChain(); ccRenderInspector();
        scheduleCcPreview();
      }
    }
  });
  return cardEl;
}
function ccRenderChain() {
  const filterHost = $("cc-stage-filter");
  const chain = $("cc-chain");
  if (!filterHost || !chain) return;
  const host = chain.closest(".cc-chainbar") || chain;
  const focusKey = captureFocusKey(host);
  filterHost.innerHTML = "";
  for (const stage of ["All", ...ccStages]) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "cc-chip" +
      (stage === ccStageFilter ? " on" : "");
    chip.textContent = stage;
    chip.dataset.focusKey = "stage:" + stage;
    chip.setAttribute("aria-pressed",
                      String(stage === ccStageFilter));
    chip.addEventListener("click", () => {
      ccStageFilter = stage; ccRenderChain(); });
    filterHost.appendChild(chip);
  }
  chain.innerHTML = "";
  chain.classList.toggle("cc-chain-nodes",
                         ccChainView === "nodes");
  if (ccChainView === "nodes") {
    ccRenderNodeGraph(chain);
    restoreFocusKey(host, focusKey);
    return;
  }
  if (!ccStack.length) {
    chain.innerHTML =
      "<div class='cc-chain-empty'>Chain empty — click or drag " +
      "a tool, pick a look, or " +
      "<button type=\"button\" id=\"cc-starter\">start with " +
      "Balance → Exposure → Bloom → Vignette → Grain</button>" +
      "</div>";
    $("cc-starter").addEventListener("click", () => {
      for (const id of ["colour.balance", "colour.exposure",
                        "fx.bloom", "fx.vignette", "fx.grain"]) {
        const layer = ccNewLayer(id);
        if (layer) ccStack.push(layer);
      }
      ccSelected = ccStack.length ? ccStack[0].uid : "";
      ccRenderChain(); ccRenderInspector();
      scheduleCcPreview();
    });
  }
  ccStack.forEach((layer, idx) => {
    if (ccIsGroup(layer)) {
      const groupCard = ccRenderGroupCard(layer, idx);
      if (groupCard) chain.appendChild(groupCard);
      return;
    }
    const desc = ccDescriptor(layer.effect_id) || {};
    if (ccStageFilter !== "All" && desc.stage !== ccStageFilter)
      return;
    const cardEl = document.createElement("div");
    cardEl.className = "cc-layer" +
      (layer.uid === ccSelected ? " selected" : "") +
      (layer.enabled ? "" : " bypassed") +
      (layer.locked ? " locked" : "");
    cardEl.draggable = !layer.locked;
    cardEl.dataset.uid = layer.uid;
    cardEl.setAttribute("role", "listitem");
    cardEl.setAttribute("aria-label",
      `Layer ${idx + 1} of ${ccStack.length}: ${layer.name}, ` +
      `${desc.stage || ""} stage, target ${layer.target}, ` +
      `${layer.enabled ? "on" : "bypassed"}` +
      `${layer.locked ? ", locked" : ""}` +
      `${layer.uid === ccSelected ? ", selected" : ""}`);
    cardEl.innerHTML =
      `<span class="cc-layer-stripe cc-stage-` +
      `${esc(String(desc.stage || "").toLowerCase())}"></span>` +
      `<div class="cc-layer-head">` +
      `<span class="cc-drag" title="Drag to reorder" ` +
      `aria-hidden="true">⠿</span>` +
      `<button type="button" class="cc-layer-name" ` +
      `data-focus-key="${esc(layer.uid)}:name"` +
      (layer.uid === ccSelected
        ? ` aria-current="true"` : "") +
      ` aria-label="Select layer ${idx + 1}: ` +
      `${esc(layer.name)}">` +
      `${idx + 1}. ${esc(layer.name)}</button></div>` +
      `<div class="cc-layer-meta">` +
      `<span class="cc-stage-chip cc-stage-` +
      `${esc(String(desc.stage || "").toLowerCase())}">` +
      `${esc(desc.stage || "")}</span>` +
      `<span class="pill">${esc(layer.target)}</span>` +
      ((desc.needs || []).length
        ? `<span class="pill">needs ${esc(desc.needs.join("+"))}</span>`
        : "") + `</div>` +
      `<div class="cc-layer-row">` +
      `<label class="check"><input type="checkbox" ` +
      `class="cc-bypass" data-focus-key="${esc(layer.uid)}:bypass" ` +
      `aria-label="Enable layer ${esc(layer.name)}" ` +
      `${layer.enabled ? "checked" : ""}> On</label>` +
      `<button type="button" class="cc-lock" ` +
      `data-focus-key="${esc(layer.uid)}:lock" ` +
      `aria-pressed="${layer.locked}" ` +
      `aria-label="${layer.locked ? "Unlock" : "Lock"} layer ` +
      `${esc(layer.name)}" title="Lock layer">` +
      `${layer.locked ? "🔒" : "🔓"}</button>` +
      `<button type="button" class="cc-up" ` +
      `data-focus-key="${esc(layer.uid)}:up" ` +
      `aria-label="Move layer ${esc(layer.name)} earlier" ` +
      `title="Move earlier (keyboard reorder)">←</button>` +
      `<button type="button" class="cc-down" ` +
      `data-focus-key="${esc(layer.uid)}:down" ` +
      `aria-label="Move layer ${esc(layer.name)} later" ` +
      `title="Move later (keyboard reorder)">→</button>` +
      `<button type="button" class="cc-dup" ` +
      `data-focus-key="${esc(layer.uid)}:dup" ` +
      `aria-label="Duplicate layer ${esc(layer.name)}" ` +
      `title="Duplicate layer">⧉</button>` +
      `<button type="button" class="cc-del" ` +
      `data-focus-key="${esc(layer.uid)}:del" ` +
      `aria-label="Delete layer ${esc(layer.name)}" ` +
      `title="Delete layer">✕</button></div>` +
      `<label class="cc-strength">Strength ` +
      `<input type="range" class="cc-opacity" min="0" max="1" ` +
      `data-focus-key="${esc(layer.uid)}:opacity" ` +
      `aria-label="Strength of layer ${esc(layer.name)}" ` +
      `step="0.01" value="${layer.opacity}">` +
      `<input type="number" class="cc-opacity-num" min="0" ` +
      `max="100" step="1" ` +
      `data-focus-key="${esc(layer.uid)}:opacity-num" ` +
      `aria-label="Strength percent of layer ` +
      `${esc(layer.name)}" ` +
      `value="${Math.round(layer.opacity * 100)}">%` +
      `</label>` +
      `<label class="cc-blend-label">Blend ` +
      `<select class="cc-blend" ` +
      `data-focus-key="${esc(layer.uid)}:blend" ` +
      `aria-label="Blend mode of layer ${esc(layer.name)}">` +
      ccBlendModes.map((m) =>
        `<option value="${esc(m)}"` +
        `${m === layer.blend ? " selected" : ""}>${esc(m)}</option>`
      ).join("") + `</select></label>`;
    cardEl.addEventListener("click", () =>
      ccSelectLayer(layer.uid));
    cardEl.querySelector(".cc-bypass")
      .addEventListener("change", (e) => {
        layer.enabled = e.target.checked;
        // Inspector Enabled checkbox must not go stale.
        ccRenderChain(); ccRenderInspector();
        scheduleCcPreview();
      });
    cardEl.querySelector(".cc-lock")
      .addEventListener("click", (e) => {
        e.stopPropagation();
        layer.locked = !layer.locked;
        ccNoteEdit();
        ccRenderChain(); ccRenderInspector();
        ccStatus(`Layer “${layer.name}” ${layer.locked
          ? "locked" : "unlocked"}.`);
      });
    cardEl.querySelector(".cc-up")
      .addEventListener("click", (e) => {
        e.stopPropagation(); ccMoveLayer(layer.uid, -1); });
    cardEl.querySelector(".cc-down")
      .addEventListener("click", (e) => {
        e.stopPropagation(); ccMoveLayer(layer.uid, 1); });
    cardEl.querySelector(".cc-dup")
      .addEventListener("click", (e) => {
        e.stopPropagation();
        ccDuplicateLayer(layer.uid);
      });
    cardEl.querySelector(".cc-del")
      .addEventListener("click", (e) => {
        e.stopPropagation();
        ccDeleteLayer(layer.uid);
      });
    const opacity = cardEl.querySelector(".cc-opacity");
    opacity.addEventListener("input", () => {
      layer.opacity = Number(opacity.value);
      const num = cardEl.querySelector(".cc-opacity-num");
      if (num) num.value = Math.round(layer.opacity * 100);
      // Keep the inspector strength in sync without rebuilding
      // it under the pointer.
      if (layer.uid === ccSelected) {
        const insp = document.querySelector(".cc-insp-opacity");
        const inspNum = document.querySelector(
          ".cc-insp-opacity-num");
        if (insp) insp.value = layer.opacity;
        if (inspNum) inspNum.value = layer.opacity;
      }
      scheduleCcPreview();
    });
    ccWireStrengthNumeric(cardEl, layer, opacity);
    const blend = cardEl.querySelector(".cc-blend");
    blend.addEventListener("change", () => {
      layer.blend = blend.value;
      ccRenderInspector(); scheduleCcPreview(); });
    cardEl.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/plain", JSON.stringify(
        { kind: "cc-layer", uid: layer.uid }));
      e.dataTransfer.effectAllowed = "move";
    });
    cardEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      cardEl.classList.add("drop-target");
    });
    cardEl.addEventListener("dragleave", () =>
      cardEl.classList.remove("drop-target"));
    cardEl.addEventListener("drop", (e) => {
      e.preventDefault();
      cardEl.classList.remove("drop-target");
      ccHandleDrop(e, idx);
    });
    chain.appendChild(cardEl);
  });
  if (ccStack.length && !chain.children.length)
    chain.innerHTML = "<p class='hint'>No layers in the " +
      `${esc(ccStageFilter)} stage — the chain still runs ` +
      "every layer; this filter only hides cards.</p>";
  restoreFocusKey(host, focusKey);
}
function ccHandleDrop(e, atIndex) {
  let data = null;
  try {
    data = JSON.parse(e.dataTransfer.getData("text/plain"));
  } catch (err) { return; }
  if (!data) return;
  if (data.kind === "cc-tool") {
    ccAddLayer(data.effect_id,
               atIndex === undefined ? ccStack.length : atIndex);
  } else if (data.kind === "cc-layer") {
    const found = ccFindLayer(data.uid);
    if (!found) return;
    if (found.layer.locked) {
      ccStatus("That layer is locked — unlock it to reorder.");
      return;
    }
    const [moved] = found.parent.splice(found.index, 1);
    // Drop ON a card = take that card's place. The old
    // insert-before math (to -= 1 when dragging forward) made
    // dragging the first card onto the second a silent no-op.
    const to = atIndex === undefined ? ccStack.length : atIndex;
    ccStack.splice(Math.max(0, Math.min(to, ccStack.length)),
                   0, moved);
    ccSelected = moved.uid;
    ccRenderChain(); ccRenderInspector();
    scheduleCcPreview();
  }
}
// ---- Production grade tools (bundle 9): wheels, channel
// curves, qualifier eyedropper, undo/redo + snapshots ----
// Wheel math: a wheel's three params split into master (mean
// deviation from neutral) + chromatic vector in the sum-zero
// plane, projected on orthonormal e1=(2,-1,-1)/sqrt6 (red) and
// e2=(0,1,-1)/sqrt2 (green-vs-blue). Dragging the puck changes
// only the chromatic part; the master slider shifts all three.
function ccWheelProject(devs, scale) {
  const master = (devs[0] + devs[1] + devs[2]) / 3;
  const c = devs.map((d) => d - master);
  const s = scale || 1;
  return { master,
    u: (2 * c[0] - c[1] - c[2]) / Math.sqrt(6) / s,
    v: (c[1] - c[2]) / Math.sqrt(2) / s };
}
function ccWheelCompose(master, u, v, scale) {
  const s = scale || 1;
  const e1 = [2, -1, -1].map((x) => x / Math.sqrt(6));
  const e2 = [0, 1, -1].map((x) => x / Math.sqrt(2));
  return [0, 1, 2].map((i) =>
    master + s * (u * e1[i] + v * e2[i]));
}
function ccRgbToHsv(r, g, b) {
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
  const d = mx - mn;
  let h = 0;
  if (d) {
    if (mx === r) h = ((g - b) / d) % 6;
    else if (mx === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60; if (h < 0) h += 360;
  }
  return { h, s: mx ? d / mx : 0, v: mx };
}
function ccContainRect(cw, ch, iw, ih) {
  // object-fit:contain letterbox of an iw x ih image in cw x ch.
  if (!cw || !ch || !iw || !ih) return null;
  const k = Math.min(cw / iw, ch / ih);
  const w = iw * k, h = ih * k;
  return { x: (cw - w) / 2, y: (ch - h) / 2, w, h };
}
// Undo/redo: every edit path funnels through scheduleCcPreview,
// so noting the serialized stack there captures param drags,
// chain edits, look/preset loads and clears alike. Rapid edits
// inside the coalesce window are one undo step (a slider drag),
// not fifty.
function ccHistoryNote(hist, next, now) {
  if (next === hist.last) return false;
  const coalesce = now - hist.lastAt < 700 && hist.past.length;
  if (!coalesce) {
    hist.past.push(hist.last);
    if (hist.past.length > 60) hist.past.shift();
  }
  hist.future = [];
  hist.last = next;
  hist.lastAt = now;
  return true;
}
let ccHist = { past: [], future: [], last: "[]", lastAt: 0 };
let ccSnapshots = [], ccSnapshotSeq = 0;
let ccEyedropperArmed = false;
let ccPresetCategories = {};
const ccCurveChannel = {};
function ccNoteEdit() {
  if (ccHistoryNote(ccHist, JSON.stringify(ccSerializeStack()),
                    Date.now()))
    ccRenderHistoryBar();
}
function ccApplyHistoryStack(serialized, label) {
  let entries = [];
  try { entries = JSON.parse(serialized); } catch (e) { return; }
  const layers = entries.map(ccNormalizeLayer).filter(Boolean);
  ccStack = layers;
  ccSelected = layers.length ? layers[0].uid : "";
  ccHist.last = JSON.stringify(ccSerializeStack());
  ccHist.lastAt = 0;
  ccRenderChain(); ccRenderInspector(); ccRenderHistoryBar();
  scheduleCcPreview();
  ccStatus(label + ` — ${layers.length} layer(s) in the chain.`);
}
function ccUndo() {
  if (!ccHist.past.length) {
    ccStatus("Nothing to undo."); return false;
  }
  ccHist.future.push(ccHist.last);
  ccApplyHistoryStack(ccHist.past.pop(), "Undo");
  return true;
}
function ccRedo() {
  if (!ccHist.future.length) {
    ccStatus("Nothing to redo."); return false;
  }
  ccHist.past.push(ccHist.last);
  ccApplyHistoryStack(ccHist.future.pop(), "Redo");
  return true;
}
function ccRenderHistoryBar() {
  const undo = $("cc-undo"), redo = $("cc-redo");
  if (undo) undo.disabled = !ccHist.past.length;
  if (redo) redo.disabled = !ccHist.future.length;
  if (typeof ccRenderHistoryList === "function")
    ccRenderHistoryList();
  const host = $("cc-snapshots");
  if (!host) return;
  host.innerHTML = "";
  if (!ccSnapshots.length) {
    host.innerHTML = "<span class='hint'>No snapshots yet — " +
      "Snapshot freezes this chain to compare against.</span>";
    return;
  }
  for (const snap of ccSnapshots) {
    const chip = document.createElement("span");
    chip.className = "cc-snapshot";
    chip.innerHTML =
      (snap.thumb ? `<img alt="" src="${esc(snap.thumb)}">` : "") +
      `<b>${esc(snap.name)}</b>` +
      `<span>${snap.stack.length} layer(s)</span>`;
    const mk = (label, title, fn) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label; b.title = title;
      b.setAttribute("aria-label", `${label} ${snap.name}`);
      b.addEventListener("click", fn);
      chip.appendChild(b);
    };
    mk("Compare", "Render this snapshot on the preview " +
      "(chain unchanged)", () => ccCompareSnapshot(snap));
    mk("Split", "Split two grades: this snapshot on the " +
      "right (B) against the live chain on the left (A)",
      () => ccSetGradeB(snap));
    mk("Restore", "Replace the chain with this snapshot " +
      "(undoable)", () => {
        ccApplyStackEntries(ccClone(snap.stack),
          `snapshot “${snap.name}”`, false);
      });
    mk("✕", "Delete snapshot", () => {
      if (bundle24.gradeB && bundle24.gradeB.snap === snap)
        ccClearGradeB(false);
      ccSnapshots = ccSnapshots.filter((x) => x !== snap);
      ccRenderHistoryBar();
      ccStatus(`Deleted snapshot “${snap.name}”.`);
    });
    host.appendChild(chip);
  }
}
function ccTakeSnapshot() {
  if (!ccStack.length) {
    ccStatus("Chain is empty — add a tool or look before " +
      "taking a snapshot.");
    return null;
  }
  const after = $("cc-after");
  const snap = {
    name: "Snapshot " + (++ccSnapshotSeq),
    stack: ccSerializeStack(),
    thumb: after && after.src && !after.hidden ? after.src : "",
  };
  ccSnapshots.push(snap);
  if (ccSnapshots.length > 12) ccSnapshots.shift();
  ccRenderHistoryBar();
  ccStatus(`${snap.name} taken (${snap.stack.length} layer(s)) ` +
    "— Compare renders it without touching the chain, " +
    "Restore brings it back (undoable).");
  return snap;
}
async function ccCompareSnapshot(snap) {
  const job = ccJob();
  if (!job) {
    ccStatus("Pick a job folder first — compare renders the " +
      "snapshot on its frame.");
    return;
  }
  ccStatus(`Rendering ${snap.name} for compare…`);
  const r = await api("POST", "/api/effects/apply", {
    job_dir: job, frame: ccFrame(), stack: ccClone(snap.stack),
    preview_width: previewWidthFor(false),
  }).catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.path) {
    ccStatus("Compare failed: " +
      ((r && r.error) || "no preview returned"));
    return;
  }
  await ccPaintPreview(r);
  ccStatus(`Comparing ${snap.name} — the chain is unchanged; ` +
    "Preview re-renders the current chain.");
}
// ---- Bundle 22: history panels, Relight snapshots,
// favourite/recent tools, numeric chain strength, export
// presets -----------------------------------------------------
// History model (shared): {past: [serialized...], future:
// [serialized...], last: serialized, lastAt}. past is oldest-
// first, future is a stack (top = next redo). The panel lists
// past + current + future chronologically with a label derived
// from the diff to the previous step, and clicking a step
// jumps there without destroying the steps after it (they stay
// redoable until the next real edit, exactly like undo/redo).
function historyEntries(hist) {
  return [...hist.past, hist.last, ...[...hist.future].reverse()];
}
function historyJump(hist, index) {
  const entries = historyEntries(hist);
  if (index < 0 || index >= entries.length) return null;
  hist.past = entries.slice(0, index);
  hist.last = entries[index];
  hist.future = entries.slice(index + 1).reverse();
  hist.lastAt = 0;
  return hist.last;
}
function ccFlatLayers(entries, out) {
  out = out || [];
  for (const e of entries || []) {
    out.push(e);
    if (e && e.children) ccFlatLayers(e.children, out);
  }
  return out;
}
function ccHistoryLabel(prevSerialized, nextSerialized) {
  let prev = [], next = [];
  try { prev = JSON.parse(prevSerialized || "[]"); } catch (e) {}
  try { next = JSON.parse(nextSerialized || "[]"); } catch (e) {}
  if (!Array.isArray(prev)) prev = [];
  if (!Array.isArray(next)) next = [];
  const flatPrev = ccFlatLayers(prev), flatNext = ccFlatLayers(next);
  if (!flatPrev.length && !flatNext.length) return "Empty chain";
  if (!flatPrev.length)
    return flatNext.length === 1
      ? `Add ${flatNext[0].name || "layer"}`
      : `Load chain (${flatNext.length} layers)`;
  if (!flatNext.length) return "Clear chain";
  const prevByUid = new Map(flatPrev.map((l) => [l.uid, l]));
  const nextByUid = new Map(flatNext.map((l) => [l.uid, l]));
  for (const l of flatNext)
    if (!prevByUid.has(l.uid))
      return `Add ${l.name || "layer"}`;
  for (const l of flatPrev)
    if (!nextByUid.has(l.uid))
      return `Remove ${l.name || "layer"}`;
  const prevOrder = flatPrev.map((l) => l.uid).join(",");
  const nextOrder = flatNext.map((l) => l.uid).join(",");
  if (prevOrder !== nextOrder) return "Reorder chain";
  for (const l of flatNext) {
    const before = prevByUid.get(l.uid);
    if (JSON.stringify(before) === JSON.stringify(l)) continue;
    const layerName = l.name || "layer";
    if (before.enabled !== l.enabled)
      return `${l.enabled ? "Enable" : "Bypass"} ${layerName}`;
    if (before.opacity !== l.opacity &&
        JSON.stringify({ ...before, opacity: 0 }) ===
        JSON.stringify({ ...l, opacity: 0 }))
      return `Strength ${layerName} ` +
        `${Math.round((l.opacity || 0) * 100)}%`;
    if (before.locked !== l.locked)
      return `${l.locked ? "Lock" : "Unlock"} ${layerName}`;
    return `Edit ${layerName}`;
  }
  return "Edit chain";
}
function renderHistoryList(hostId, countId, hist, labelFn,
                           jumpFn, emptyText) {
  const host = $(hostId);
  if (!host) return;
  const entries = historyEntries(hist);
  const current = hist.past.length;
  const count = $(countId);
  if (count)
    count.textContent = entries.length > 1
      ? `(${current + 1} of ${entries.length})` : "";
  host.innerHTML = "";
  if (entries.length <= 1) {
    const li = document.createElement("li");
    li.className = "history-empty hint";
    li.textContent = emptyText;
    host.appendChild(li);
    return;
  }
  entries.forEach((entry, i) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "history-step" +
      (i === current ? " current" : "") +
      (i > current ? " future" : "");
    const label = i === 0 ? labelFn(null, entry)
      : labelFn(entries[i - 1], entry);
    btn.textContent = `${i + 1}. ${label}` +
      (i === current ? " — current" : "");
    btn.title = i === current
      ? "This is the current state"
      : `Jump to step ${i + 1}: ${label} (later steps stay ` +
        "redoable until you edit again)";
    if (i === current) btn.setAttribute("aria-current", "true");
    btn.addEventListener("click", () => jumpFn(i));
    li.appendChild(btn);
    host.appendChild(li);
  });
  const currentBtn = host.querySelector(".history-step.current");
  if (currentBtn && currentBtn.scrollIntoView)
    currentBtn.scrollIntoView({ block: "nearest" });
}
function ccRenderHistoryList() {
  renderHistoryList("cc-history-list", "cc-history-count",
    ccHist, ccHistoryLabel, ccJumpHistory,
    "No edits yet — add a tool or a look and each edit " +
    "lands here as a clickable step.");
}
function ccJumpHistory(index) {
  const target = historyJump(ccHist, index);
  if (target === null) return false;
  ccApplyHistoryStack(target, `History step ${index + 1}`);
  return true;
}
// -- Relight undo/redo + history + snapshots ------------------
// Relight had no undo at all: a stray slider drag or preset
// click destroyed the rig. The serialized sliderSettings() is
// the document; every live-relight queue notes an edit
// (coalesced like CC, so a drag is one step), and undo/redo/
// history-jump re-apply through applySettingsToSliders, the
// same path presets use. Snapshots freeze settings (+ the
// relit frame when one is up) to compare via the reference
// wipe or restore undoably. Session-only, like CC snapshots.
let relHist = { past: [], future: [], last: null, lastAt: 0 };
let relHistApplying = false;
let relSnapshots = [], relSnapshotSeq = 0;
function relSerialize() {
  try { return JSON.stringify(sliderSettings()); }
  catch (e) { return null; }
}
function relNoteEdit(forceStep) {
  if (relHistApplying) return false;
  // Discrete loads (preset / snapshot / timeline / project)
  // are their own history step, never coalesced into the
  // slider drag that happened just before them.
  if (forceStep) relHist.lastAt = 0;
  const next = relSerialize();
  if (next === null) return false;
  if (relHist.last === null) {
    relHist.last = next;
    relRenderHistoryBar();
    return false;
  }
  if (ccHistoryNote(relHist, next, Date.now())) {
    relRenderHistoryBar();
    return true;
  }
  return false;
}
const REL_HISTORY_LABELS = {
  style: "Style", cel_steps: "Cel bands",
  specular_strength: "Specular", shadow_strength: "Shadows",
  glow_strength: "Glow", gobo_pattern: "Gobo",
  alpha_bypass: "Alpha bypass", key: "Key light",
  fill: "Fill light", rim: "Rim light", back: "Back light",
  lights: "Lights", overlays: "Overlays",
  animation: "Light animation",
};
function relHistoryLabel(prevSerialized, nextSerialized) {
  if (!prevSerialized) return "Start (current rig)";
  let prev = {}, next = {};
  try { prev = JSON.parse(prevSerialized); } catch (e) {}
  try { next = JSON.parse(nextSerialized); } catch (e) {}
  const keys = [...new Set([...Object.keys(prev || {}),
                             ...Object.keys(next || {})])];
  for (const key of keys) {
    if (JSON.stringify(prev[key]) ===
        JSON.stringify(next[key])) continue;
    const label = REL_HISTORY_LABELS[key] ||
      key.replace(/_/g, " ");
    return `Edit ${label}`;
  }
  return "Edit lighting";
}
function relApplyHistory(label) {
  let settings = null;
  try { settings = JSON.parse(relHist.last); } catch (e) {}
  if (!settings) return false;
  relHistApplying = true;
  try { applySettingsToSliders(settings, label, ""); }
  finally { relHistApplying = false; }
  // Canonicalise: the re-applied rig may serialize slightly
  // differently (dirty-only extra tools), and that difference
  // must not become a phantom edit that clears redo.
  const canonical = relSerialize();
  if (canonical !== null) relHist.last = canonical;
  relHist.lastAt = 0;
  relRenderHistoryBar();
  queueLiveRelight();
  $("rel-status").textContent =
    `${label} — lighting restored; ` +
    `${relHist.past.length} step(s) back, ` +
    `${relHist.future.length} redoable.`;
  return true;
}
function relUndo() {
  if (!relHist.past.length) {
    $("rel-status").textContent = "Nothing to undo.";
    return false;
  }
  relHist.future.push(relHist.last);
  relHist.last = relHist.past.pop();
  return relApplyHistory("Undo");
}
function relRedo() {
  if (!relHist.future.length) {
    $("rel-status").textContent = "Nothing to redo.";
    return false;
  }
  relHist.past.push(relHist.last);
  relHist.last = relHist.future.pop();
  return relApplyHistory("Redo");
}
function relJumpHistory(index) {
  if (historyJump(relHist, index) === null) return false;
  return relApplyHistory(`History step ${index + 1}`);
}
function relRenderHistoryBar() {
  const undo = $("rel-undo"), redo = $("rel-redo");
  if (undo) undo.disabled = !relHist.past.length;
  if (redo) redo.disabled = !relHist.future.length;
  if (relHist.last !== null)
    renderHistoryList("rel-history-list", "rel-history-count",
      relHist, relHistoryLabel, relJumpHistory,
      "No lighting edits yet — move a light or a slider " +
      "and each edit lands here as a clickable step.");
  const host = $("rel-snapshots");
  if (!host) return;
  host.innerHTML = "";
  if (!relSnapshots.length) {
    host.innerHTML = "<span class='hint'>No snapshots yet — " +
      "Snapshot freezes this rig to compare against.</span>";
    return;
  }
  for (const snap of relSnapshots) {
    const chip = document.createElement("span");
    chip.className = "cc-snapshot rel-snapshot";
    chip.innerHTML =
      (snap.thumb ? `<img alt="" src="${esc(snap.thumb)}">`
                  : "") +
      `<b>${esc(snap.name)}</b>`;
    const mk = (label, title, fn) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label; b.title = title;
      b.setAttribute("aria-label", `${label} ${snap.name}`);
      b.addEventListener("click", fn);
      chip.appendChild(b);
    };
    mk("Compare", "Wipe this snapshot against the live " +
      "relight (rig unchanged)", () => relCompareSnapshot(snap));
    mk("Restore", "Replace the rig with this snapshot " +
      "(undoable)", () => relRestoreSnapshot(snap));
    mk("✕", "Delete snapshot", () => {
      relSnapshots = relSnapshots.filter((x) => x !== snap);
      relRenderHistoryBar();
      $("rel-status").textContent =
        `Deleted snapshot “${snap.name}”.`;
    });
    host.appendChild(chip);
  }
}
function relTakeSnapshot() {
  const serialized = relSerialize();
  if (serialized === null) {
    $("rel-status").textContent =
      "Could not read the current rig for a snapshot.";
    return null;
  }
  const overlay = $("rel-overlay");
  const snap = {
    name: "Snapshot " + (++relSnapshotSeq),
    settings: JSON.parse(serialized),
    // Only a relit frame is a truthful thumbnail; a source
    // frame would compare the snapshot against the unlit
    // clip. Without one, Compare renders the snapshot.
    thumb: overlay && !overlay.hidden &&
      overlay.getAttribute("src") ? overlay.src : "",
  };
  relSnapshots.push(snap);
  if (relSnapshots.length > 12) relSnapshots.shift();
  relRenderHistoryBar();
  $("rel-status").textContent =
    `${snap.name} taken — Compare wipes it against the ` +
    "live relight, Restore brings the rig back (undoable).";
  return snap;
}
function relRestoreSnapshot(snap) {
  applySettingsToSliders(
    JSON.parse(JSON.stringify(snap.settings)), snap.name, "");
  relNoteEdit();
  queueLiveRelight();
  $("rel-status").textContent =
    `Restored ${snap.name} — Undo brings the previous rig ` +
    "back.";
}
async function relCompareSnapshot(snap) {
  if (snap.thumb) {
    setRelReference(snap.thumb, snap.name);
    $("rel-status").textContent =
      `Comparing ${snap.name} — wipe or hold against the ` +
      "live relight; the rig is unchanged.";
    return true;
  }
  const job = $("rel-job").value.trim();
  if (!job) {
    $("rel-status").textContent =
      "Pick a job folder first — compare renders the " +
      "snapshot on its frame.";
    return false;
  }
  $("rel-status").textContent =
    `Rendering ${snap.name} for compare…`;
  const r = await api("POST", "/api/relight-frame", {
    job_dir: job,
    frame: typeof relPlayer !== "undefined" && relPlayer
      ? relPlayer.frame : 0,
    preview_width: 720,
    settings: JSON.parse(JSON.stringify(snap.settings)),
  }).catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.path) {
    $("rel-status").textContent = "Compare failed: " +
      ((r && r.error) || "no preview returned");
    return false;
  }
  snap.thumb = (await fileUrl(r.path)) + "&t=" + Date.now();
  setRelReference(snap.thumb, snap.name);
  relRenderHistoryBar();
  $("rel-status").textContent =
    `Comparing ${snap.name} — wipe or hold against the ` +
    "live relight; the rig is unchanged.";
  return true;
}
// -- Favourite / recent tools ---------------------------------
// Starred tools and the last-used tools pin to the top of the
// Tools browser (research §6.1: search + favourites + recent
// on top, categories below). Persisted in settings
// (engine-validated id lists); unknown ids render nothing.
let ccToolFavourites = [], ccToolRecents = [];
function ccSaveToolLists() {
  if (state.settings) {
    state.settings.cc_tool_favourites = [...ccToolFavourites];
    state.settings.cc_tool_recents = [...ccToolRecents];
  }
  saveSettings({ cc_tool_favourites: [...ccToolFavourites],
                 cc_tool_recents: [...ccToolRecents] })
    .catch((e) => ccStatus(
      "Could not save favourite/recent tools: " + e.message));
}
function ccToggleFavourite(effectId) {
  const at = ccToolFavourites.indexOf(effectId);
  if (at >= 0) ccToolFavourites.splice(at, 1);
  else ccToolFavourites.push(effectId);
  ccSaveToolLists();
  ccRenderTools();
  const desc = ccDescriptor(effectId);
  ccStatus(at >= 0
    ? `Removed ${desc ? desc.label : effectId} from favourites.`
    : `Starred ${desc ? desc.label : effectId} — it now pins ` +
      "to the top of Tools.");
  return at < 0;
}
function ccNoteToolUsed(effectId) {
  if (!effectId) return;
  const next = [effectId,
    ...ccToolRecents.filter((id) => id !== effectId)]
    .slice(0, 12);
  if (JSON.stringify(next) === JSON.stringify(ccToolRecents))
    return;
  ccToolRecents = next;
  ccSaveToolLists();
  // Re-render so Recent pins the tool just added; focus is
  // restored by focus-key inside ccRenderTools.
  ccRenderTools();
}
function ccToolRow(desc) {
  const row = document.createElement("div");
  row.className = "cc-tool-row";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "cc-tool" +
    (desc.previewable === false ? " cc-tool-unavailable" : "");
  btn.draggable = desc.previewable !== false;
  btn.dataset.focusKey = "tool:" + desc.id;
  // Not `disabled`: a disabled button is unfocusable, so
  // keyboard/screen-reader users could never discover why
  // these two effects cannot join a colour stack. It stays
  // focusable, marked aria-disabled, and explains on click.
  if (desc.previewable === false)
    btn.setAttribute("aria-disabled", "true");
  btn.setAttribute("aria-label", desc.previewable === false
    ? `${desc.label} (${desc.stage} stage) — not available ` +
      "in a colour stack"
    : `Add ${desc.label} (${desc.stage} stage) to the ` +
      "layer chain");
  btn.title = desc.previewable === false
    ? (desc.preview_note || "Not previewable in a colour stack")
    : `Add ${desc.label} (${desc.stage}) — click, or drag ` +
      "into the layer chain";
  btn.innerHTML =
    `<span class="cc-tool-name">${esc(desc.label)}</span>` +
    `<span class="cc-stage-chip cc-stage-` +
    `${esc(desc.stage.toLowerCase())}">` +
    `${esc(desc.stage)}</span>` +
    ((desc.needs || []).length
      ? `<span class="cc-tool-needs">needs ` +
        `${esc(desc.needs.join("+"))}</span>` : "") +
    (desc.previewable === false
      ? `<span class="cc-tool-needs">pass chain only</span>`
      : "");
  btn.addEventListener("click", () => {
    if (desc.previewable === false) {
      ccStatus(desc.preview_note ||
        `${desc.label} runs in the pass chain, not a ` +
        "colour stack.");
      return;
    }
    ccAddLayer(desc.id);
  });
  btn.addEventListener("dragstart", (e) => {
    e.dataTransfer.setData("text/plain", JSON.stringify(
      { kind: "cc-tool", effect_id: desc.id }));
    e.dataTransfer.effectAllowed = "copy";
  });
  const star = document.createElement("button");
  star.type = "button";
  const fav = ccToolFavourites.includes(desc.id);
  star.className = "cc-tool-star" + (fav ? " on" : "");
  star.textContent = fav ? "★" : "☆";
  star.dataset.focusKey = "tool-star:" + desc.id;
  star.setAttribute("aria-pressed", String(fav));
  star.setAttribute("aria-label",
    `${fav ? "Remove" : "Add"} ${desc.label} ` +
    `${fav ? "from" : "to"} favourite tools`);
  star.title = fav ? "Remove from favourites"
                   : "Star as a favourite tool";
  star.addEventListener("click", (e) => {
    e.stopPropagation();
    ccToggleFavourite(desc.id);
  });
  row.append(btn, star);
  return row;
}
// -- Numeric strength on chain cards --------------------------
// The card slider showed a read-only %; typing an exact
// strength (50, not 49 or 51 from a drag) now works on the
// card itself, synced with slider + inspector both ways.
function ccWireStrengthNumeric(cardEl, layer, slider) {
  const num = cardEl.querySelector(".cc-opacity-num");
  if (!num) return;
  const syncInspector = () => {
    if (layer.uid !== ccSelected) return;
    const insp = document.querySelector(".cc-insp-opacity");
    const inspNum = document.querySelector(
      ".cc-insp-opacity-num");
    if (insp) insp.value = layer.opacity;
    if (inspNum) inspNum.value = layer.opacity;
  };
  num.addEventListener("pointerdown", (e) => {
    // Typing/selecting in the field must not start a card drag.
    e.stopPropagation();
    cardEl.draggable = false;
  });
  num.addEventListener("blur", () => {
    cardEl.draggable = !layer.locked;
    num.value = Math.round(layer.opacity * 100);
  });
  num.addEventListener("click", (e) => e.stopPropagation());
  const apply = () => {
    const raw = num.value.trim();
    const pct = Number(raw);
    if (raw === "" || !Number.isFinite(pct)) {
      num.value = Math.round(layer.opacity * 100);
      return;
    }
    const clamped = Math.min(100, Math.max(0, pct));
    layer.opacity = Math.round(clamped) / 100;
    slider.value = layer.opacity;
    syncInspector();
    scheduleCcPreview();
  };
  num.addEventListener("input", apply);
  num.addEventListener("change", () => {
    apply();
    num.value = Math.round(layer.opacity * 100);
    ccRenderInspector();
  });
}
// -- Export presets (YouTube / TikTok / Archive) --------------
// Engine-validated complete Output Module states (status
// payload export_presets; the local mirror only covers an
// older engine that does not send them). Applying one sets
// mode/container/codec/CRF/EXR companion AND every Format
// Option, then saves through the same settings patch a manual
// edit uses — no stale crop/resize survives a preset click.
const EXPORT_PRESETS_FALLBACK = [
  { id: "youtube", label: "YouTube",
    description: "MP4 H.264 (High profile, CRF 16), fitted " +
      "inside 3840x2160 without upscaling",
    output_mode: "video", image_format: "png",
    video_container: "mp4", video_codec: "h264",
    video_crf: 16, exr_companion: false,
    options: { resize_width: 3840, resize_height: 2160,
      lock_aspect: true, resize_fit_only: true,
      codec_profile: "high" } },
  { id: "tiktok", label: "TikTok",
    description: "MP4 H.264 (High profile, CRF 18), fitted " +
      "inside 1080x1920 without upscaling or cropping",
    output_mode: "video", image_format: "png",
    video_container: "mp4", video_codec: "h264",
    video_crf: 18, exr_companion: false,
    options: { resize_width: 1080, resize_height: 1920,
      lock_aspect: true, resize_fit_only: true,
      codec_profile: "high" } },
  { id: "archive", label: "Archive",
    description: "16-bit TIFF sequence at source size plus " +
      "a multi-layer EXR companion (half float, ZIP)",
    output_mode: "sequence", image_format: "tiff",
    video_container: "mp4", video_codec: "h264",
    video_crf: 18, exr_companion: true,
    options: { depth: 16, channels: "rgb",
      exr_depth: "half", exr_compression: "zip" } },
];
function exportPresets() {
  const fromEngine = state && state.export_presets;
  return Array.isArray(fromEngine) && fromEngine.length
    ? fromEngine : EXPORT_PRESETS_FALLBACK;
}
function exportPresetFullOptions(preset) {
  // Start from Format Option defaults so a preset is a
  // complete state even when the engine sent only overrides.
  const out = {};
  for (const [key, , kind, def] of FORMAT_OPTION_FIELDS)
    out[key] = kind === "check" ? !!def
      : key === "premultiplied" ? true
      : kind === "select" ? (key === "depth"
          ? Number(def[0][0]) : def[0][0])
      : def;
  return { ...out, ...(preset.options || {}) };
}
function applyExportPreset(prefix, presetId) {
  const preset = exportPresets()
    .find((p) => p.id === presetId);
  if (!preset) return false;
  const isGen = prefix === "gen";
  const say = (msg) => {
    const el = $(isGen ? "gen-status" : "rel-status");
    if (el) el.textContent = msg;
  };
  buildFormatOptions(prefix);
  // Relight's Format select has no EXR-primary option; the
  // archive preset is sequence + EXR companion there too.
  $(prefix + "-output-mode").value = preset.output_mode;
  $(prefix + "-imgfmt").value = preset.image_format;
  $(prefix + "-container").value = preset.video_container;
  $(prefix + "-codec").value = preset.video_codec;
  $(prefix + "-crf").value = preset.video_crf;
  $(isGen ? "gen-exr-companion" : "rel-also-exr").checked =
    !!preset.exr_companion;
  restoreFormatOptions(prefix,
    exportPresetFullOptions(preset));
  if (isGen) {
    enforceFormatForInput();
    renderOutputModule();
  } else {
    renderRelightOutputModule();
    syncFormatOptions("rel");
  }
  const forced = isGen &&
    preset.output_mode === "video" &&
    $("gen-output-mode").value !== "video";
  let patch;
  try {
    patch = isGen ? generateSettingsPatch()
                  : relightSettingsPatch();
  } catch (e) {
    say(`Export preset “${preset.label}” applied to the ` +
      `panel but not saved: ${e.message}`);
    return true;
  }
  saveSettings(patch).catch((e) => say(
    `Export preset “${preset.label}” applied but could not ` +
    `be saved: ${e.message}`));
  say(forced
    ? `Export preset “${preset.label}” needs a video input — ` +
      "the still/image input forced an image sequence, so " +
      "the video settings are saved for when a clip is " +
      "picked. " + preset.description + "."
    : `Export preset “${preset.label}” applied and saved: ` +
      preset.description + ". Format Options were reset to " +
      "the preset (no stale crop/resize carried over).");
  return true;
}
function buildExportPresetRow(prefix, anchor) {
  if (!anchor || $(prefix + "-export-presets")) return;
  const row = document.createElement("div");
  row.className = "export-presets";
  row.id = prefix + "-export-presets";
  const label = document.createElement("span");
  label.className = "export-presets-label";
  label.textContent = "Export preset:";
  row.appendChild(label);
  for (const preset of exportPresets()) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = `${prefix}-export-${preset.id}`;
    btn.textContent = preset.label;
    btn.title = preset.description +
      " — applies the whole Output Module state and saves it";
    btn.setAttribute("aria-label",
      `Apply ${preset.label} export preset: ` +
      preset.description);
    btn.addEventListener("click", () =>
      applyExportPreset(prefix, preset.id));
    row.appendChild(btn);
  }
  anchor.before(row);
}
// -- Bundle 22 wiring -----------------------------------------
function initBundle22() {
  // Relight undo/redo/snapshot join the centre toolbar;
  // snapshots + history sit under it (above the preview, so
  // Focus preview keeps them with the centre column).
  const toolbar = $("rel-centre-toolbar");
  if (toolbar && !$("rel-undo")) {
    const mkBtn = (id, text, title, fn) => {
      const b = document.createElement("button");
      b.type = "button"; b.id = id; b.textContent = text;
      b.title = title;
      b.addEventListener("click", fn);
      toolbar.appendChild(b);
      return b;
    };
    const undoBtn = mkBtn("rel-undo", "Undo",
      "Undo the last lighting edit (Ctrl+Z)", relUndo);
    undoBtn.id = "rel-undo";
    undoBtn.disabled = true;
    const redoBtn = mkBtn("rel-redo", "Redo",
      "Redo (Ctrl+Y / Ctrl+Shift+Z)", relRedo);
    redoBtn.id = "rel-redo";
    redoBtn.disabled = true;
    const snapBtn = mkBtn("rel-snapshot", "Snapshot",
      "Freeze this rig as a snapshot to compare or restore",
      relTakeSnapshot);
    snapBtn.id = "rel-snapshot";
    const panel = document.createElement("div");
    panel.className = "rel-history-wrap";
    panel.innerHTML =
      '<div id="rel-snapshots" class="cc-snapshots" ' +
      'aria-label="Relight snapshots"></div>' +
      '<details id="rel-history-panel" class="history-panel">' +
      '<summary id="rel-history-summary">History ' +
      '<span class="cc-count" id="rel-history-count"></span>' +
      "</summary>" +
      '<p class="hint">Every lighting edit, oldest first. ' +
      "Click a step to jump the rig to it — steps after it " +
      "stay redoable until you edit again. A slider drag " +
      "is one step.</p>" +
      '<ol id="rel-history-list" class="history-list" ' +
      'aria-label="Lighting edit history"></ol></details>';
    const bar = $("rel-reference-bar");
    if (bar) bar.after(panel); else toolbar.after(panel);
  }
  relNoteEdit();  // baseline rig = history step 1
  relRenderHistoryBar();
  ccRenderHistoryList();
  buildExportPresetRow("gen",
    document.querySelector("#section-generate " +
      ".format-options"));
  buildExportPresetRow("rel", $("rel-format-details"));
}
// ---- Colour wheels (colour.lift_gamma_gain / colour.wheels) ----
const CC_WHEELS = [
  { key: "lift", label: "Lift", neutral: 0, scale: 0.5 },
  { key: "gamma", label: "Gamma", neutral: 1, scale: 1 },
  { key: "gain", label: "Gain", neutral: 1, scale: 1 },
  { key: "offset", label: "Offset", neutral: 0, scale: 0.5 },
];
function ccWheelParams(layer, wheel) {
  return ["r", "g", "b"].map((c) =>
    Number(layer.params[wheel.key + "_" + c]));
}
function ccSetWheelParams(layer, wheel, values) {
  const desc = ccDescriptor(layer.effect_id) || {};
  ["r", "g", "b"].forEach((c, i) => {
    const name = wheel.key + "_" + c;
    const spec = (desc.params || {})[name] || {};
    let v = values[i];
    if (typeof spec.min === "number") v = Math.max(spec.min, v);
    if (typeof spec.max === "number") v = Math.min(spec.max, v);
    layer.params[name] = Math.round(v * 1000) / 1000;
  });
  ccSyncWheelNumerics(layer, wheel);
  ccSyncWheels(layer);
  scheduleCcPreview();
}
function ccSyncWheelNumerics(layer, wheel) {
  // Keep the grouped numeric sliders/numbers truthful while a
  // puck or master slider moves (no inspector rebuild).
  for (const w of wheel ? [wheel] : CC_WHEELS)
    for (const c of ["r", "g", "b"]) {
      const name = w.key + "_" + c;
      document.querySelectorAll(
        '[data-focus-key="param:' + name + '"],' +
        '[data-focus-key="param:' + name + ':number"]')
        .forEach((el) => { el.value = layer.params[name]; });
    }
}
function ccSyncWheels(layer) {
  document.querySelectorAll(".cc-wheel").forEach((el) => {
    const wheel = CC_WHEELS.find((w) => w.key === el.dataset.wheel);
    if (!wheel || el.dataset.uid !== layer.uid) return;
    const devs = ccWheelParams(layer, wheel)
      .map((v) => v - wheel.neutral);
    const { master, u, v } = ccWheelProject(devs, wheel.scale);
    const puck = el.querySelector(".cc-wheel-puck");
    const cu = Math.max(-1, Math.min(1, u));
    const cv = Math.max(-1, Math.min(1, v));
    puck.style.left = (cu / 2 + 0.5) * 100 + "%";
    puck.style.top = (0.5 - cv / 2) * 100 + "%";
    const slider = el.querySelector(".cc-wheel-master");
    if (slider && document.activeElement !== slider)
      slider.value = wheel.neutral + master;
    const readout = el.querySelector(".cc-wheel-readout");
    if (readout) readout.textContent = ccWheelParams(layer, wheel)
      .map((x) => x.toFixed(2)).join(" / ");
    el.setAttribute("aria-valuetext",
      `${wheel.label} RGB ` + ccWheelParams(layer, wheel)
        .map((x) => x.toFixed(2)).join(", "));
  });
}
function ccWheelsPanel(layer) {
  const box = document.createElement("details");
  box.className = "cc-param-group cc-wheels-box";
  box.open = true;
  box.innerHTML = "<summary>Colour wheels</summary>";
  const grid = document.createElement("div");
  grid.className = "cc-wheels";
  for (const wheel of CC_WHEELS) {
    const cell = document.createElement("div");
    cell.className = "cc-wheel-cell";
    const disc = document.createElement("div");
    disc.className = "cc-wheel";
    disc.dataset.wheel = wheel.key;
    disc.dataset.uid = layer.uid;
    disc.tabIndex = 0;
    disc.setAttribute("role", "slider");
    disc.setAttribute("aria-label", wheel.label +
      " colour wheel — drag the puck, arrow keys nudge, " +
      "double-click resets");
    disc.innerHTML = "<span class='cc-wheel-puck'></span>";
    const dragTo = (e) => {
      const r = disc.getBoundingClientRect();
      if (!r.width || !r.height) return;
      let u = ((e.clientX - r.left) / r.width - 0.5) * 2;
      let v = (0.5 - (e.clientY - r.top) / r.height) * 2;
      const mag = Math.hypot(u, v);
      if (mag > 1) { u /= mag; v /= mag; }
      const devs = ccWheelParams(layer, wheel)
        .map((x) => x - wheel.neutral);
      const { master } = ccWheelProject(devs, wheel.scale);
      ccSetWheelParams(layer, wheel,
        ccWheelCompose(master, u, v, wheel.scale)
          .map((d) => wheel.neutral + d));
    };
    disc.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      disc.setPointerCapture(e.pointerId);
      dragTo(e);
      const move = (ev) => dragTo(ev);
      const up = () => {
        disc.removeEventListener("pointermove", move);
        disc.removeEventListener("pointerup", up);
        disc.removeEventListener("pointercancel", up);
      };
      disc.addEventListener("pointermove", move);
      disc.addEventListener("pointerup", up);
      disc.addEventListener("pointercancel", up);
    });
    disc.addEventListener("dblclick", () =>
      ccSetWheelParams(layer, wheel,
        [wheel.neutral, wheel.neutral, wheel.neutral]));
    disc.addEventListener("keydown", (e) => {
      const step = e.shiftKey ? 0.2 : 0.05;
      const devs = ccWheelParams(layer, wheel)
        .map((x) => x - wheel.neutral);
      let { master, u, v } = ccWheelProject(devs, wheel.scale);
      if (e.key === "ArrowLeft") u -= step;
      else if (e.key === "ArrowRight") u += step;
      else if (e.key === "ArrowUp") v += step;
      else if (e.key === "ArrowDown") v -= step;
      else return;
      e.preventDefault();
      const mag = Math.hypot(u, v);
      if (mag > 1) { u /= mag; v /= mag; }
      ccSetWheelParams(layer, wheel,
        ccWheelCompose(master, u, v, wheel.scale)
          .map((d) => wheel.neutral + d));
    });
    const label = document.createElement("div");
    label.className = "cc-wheel-label";
    label.innerHTML = `<b>${wheel.label}</b> ` +
      "<span class='cc-wheel-readout'></span>";
    const masterRow = document.createElement("label");
    masterRow.className = "cc-wheel-master-row";
    const desc = ccDescriptor(layer.effect_id) || {};
    const spec = (desc.params || {})[wheel.key + "_r"] || {};
    masterRow.innerHTML = "Master ";
    const slider = document.createElement("input");
    slider.type = "range";
    slider.className = "cc-wheel-master";
    slider.min = spec.min !== undefined ? spec.min : -0.5;
    slider.max = spec.max !== undefined ? spec.max : 3;
    slider.step = 0.01;
    slider.dataset.focusKey = "wheel:" + wheel.key + ":master";
    slider.setAttribute("aria-label", wheel.label + " master");
    slider.addEventListener("input", () => {
      const values = ccWheelParams(layer, wheel);
      const mean = values.reduce((a, b) => a + b, 0) / 3;
      const delta = Number(slider.value) - mean;
      ccSetWheelParams(layer, wheel,
        values.map((x) => x + delta));
    });
    masterRow.appendChild(slider);
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "cc-wheel-reset";
    reset.textContent = "Reset";
    reset.setAttribute("aria-label", "Reset " + wheel.label +
      " wheel to neutral");
    reset.addEventListener("click", () =>
      ccSetWheelParams(layer, wheel,
        [wheel.neutral, wheel.neutral, wheel.neutral]));
    cell.append(label, disc, masterRow, reset);
    grid.appendChild(cell);
  }
  box.appendChild(grid);
  requestAnimationFrame(() => ccSyncWheels(layer));
  return box;
}
// ---- Channel curves (colour.curves RGB/R/G/B, hue-vs) ----
function ccChannelEditor(layer, title, channels) {
  const box = document.createElement("details");
  box.className = "cc-param-group cc-curves-box";
  box.open = true;
  box.innerHTML = `<summary>${esc(title)}</summary>`;
  const tabs = document.createElement("div");
  tabs.className = "cc-curve-tabs";
  tabs.setAttribute("role", "group");
  tabs.setAttribute("aria-label", title + " channel");
  const body = document.createElement("div");
  const stateKey = layer.uid + ":" + layer.effect_id;
  let active = channels.some((c) =>
    c.name === ccCurveChannel[stateKey])
    ? ccCurveChannel[stateKey] : channels[0].name;
  const render = () => {
    ccCurveChannel[stateKey] = active;
    tabs.innerHTML = "";
    for (const ch of channels) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "cc-chip cc-curve-tab" +
        (ch.name === active ? " on" : "");
      b.textContent = ch.label;
      b.dataset.channel = ch.name;
      b.setAttribute("aria-pressed", String(ch.name === active));
      b.addEventListener("click", () => {
        active = ch.name; render(); });
      tabs.appendChild(b);
    }
    const desc = ccDescriptor(layer.effect_id) || {};
    const spec = (desc.params || {})[active];
    body.innerHTML = "";
    const overlay = channels.filter((c) => c.name !== active)
      .map((c) => ({ color: c.color,
                     points: layer.params[c.name] }));
    body.appendChild(ccPointsEditor(layer, active, spec,
      { color: (channels.find((c) => c.name === active) || {})
          .color, overlay }));
  };
  box.append(tabs, body);
  render();
  return box;
}
// ---- Qualifier eyedropper + show-mask ----
function ccQualifierPanel(layer) {
  const box = document.createElement("details");
  box.className = "cc-param-group cc-qualifier-box";
  box.open = true;
  box.innerHTML = "<summary>Qualifier pick</summary>";
  const row = document.createElement("div");
  row.className = "cc-qualifier-row";
  const pick = document.createElement("button");
  pick.type = "button";
  pick.className = "cc-eyedropper";
  pick.textContent = ccEyedropperArmed
    ? "Click the preview…" : "Eyedropper from preview";
  pick.setAttribute("aria-pressed", String(ccEyedropperArmed));
  pick.addEventListener("click", () => {
    ccEyedropperArmed = !ccEyedropperArmed;
    pick.textContent = ccEyedropperArmed
      ? "Click the preview…" : "Eyedropper from preview";
    pick.setAttribute("aria-pressed",
                      String(ccEyedropperArmed));
    const stage = $("cc-stage");
    if (stage) stage.classList.toggle("cc-picking",
                                      ccEyedropperArmed);
    ccStatus(ccEyedropperArmed
      ? "Eyedropper armed — click a colour in the preview " +
        "to set the qualifier hue centre (Esc cancels)."
      : "Eyedropper off.");
  });
  const mask = document.createElement("button");
  mask.type = "button";
  mask.className = "cc-show-mask";
  const syncMask = () => {
    mask.textContent = layer.params.show_mask
      ? "Show mask: on" : "Show mask: off";
    mask.setAttribute("aria-pressed",
                      String(!!layer.params.show_mask));
  };
  syncMask();
  mask.addEventListener("click", () => {
    layer.params.show_mask = !layer.params.show_mask;
    syncMask();
    const check = document.querySelector(
      '[data-focus-key="param:show_mask"]');
    if (check) check.checked = layer.params.show_mask;
    scheduleCcPreview();
    ccStatus(layer.params.show_mask
      ? "Qualifier mask shown in the preview (white = " +
        "selected). Turn Show mask off to grade."
      : "Qualifier mask hidden — preview shows the grade.");
  });
  const readout = document.createElement("span");
  readout.className = "cc-qualifier-readout hint";
  readout.textContent = "Hue centre " +
    Math.round(layer.params.hue_center) + "°";
  row.append(pick, mask, readout);
  box.appendChild(row);
  return box;
}
function ccSamplePreviewAt(clientX, clientY) {
  const before = $("cc-before"), after = $("cc-after");
  const img = before && before.naturalWidth ? before : after;
  if (!img || !img.naturalWidth) {
    ccStatus("No preview frame to sample yet — render a " +
      "preview first, then pick.");
    return null;
  }
  const rect = img.getBoundingClientRect();
  const fit = ccContainRect(rect.width, rect.height,
                            img.naturalWidth, img.naturalHeight);
  if (!fit) return null;
  const fx = (clientX - rect.left - fit.x) / fit.w;
  const fy = (clientY - rect.top - fit.y) / fit.h;
  if (fx < 0 || fx > 1 || fy < 0 || fy > 1) {
    ccStatus("That click was in the letterbox — click the " +
      "image itself to sample a colour.");
    return null;
  }
  const canvas = document.createElement("canvas");
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(img, 0, 0);
  let px;
  try {
    px = ctx.getImageData(
      Math.min(canvas.width - 1, Math.floor(fx * canvas.width)),
      Math.min(canvas.height - 1,
               Math.floor(fy * canvas.height)), 1, 1).data;
  } catch (e) {
    ccStatus("Could not read that pixel (" + e.message +
      ") — set Hue centre with the slider instead.");
    return null;
  }
  return { r: px[0] / 255, g: px[1] / 255, b: px[2] / 255 };
}
function ccEyedropperPick(e) {
  if (!ccEyedropperArmed) return false;
  const layer = ccSelectedLayer();
  ccEyedropperArmed = false;
  const stage = $("cc-stage");
  if (stage) stage.classList.remove("cc-picking");
  if (!layer || layer.effect_id !== "colour.qualifier") {
    ccStatus("Select a Qualifier layer, then pick a colour.");
    ccRenderInspector();
    return true;
  }
  const rgb = ccSamplePreviewAt(e.clientX, e.clientY);
  if (rgb) {
    const hsv = ccRgbToHsv(rgb.r, rgb.g, rgb.b);
    layer.params.hue_center = Math.round(hsv.h);
    document.querySelectorAll(
      '[data-focus-key="param:hue_center"],' +
      '[data-focus-key="param:hue_center:number"]')
      .forEach((el) => { el.value = layer.params.hue_center; });
    scheduleCcPreview();
    ccStatus(`Sampled RGB ${Math.round(rgb.r * 255)}, ` +
      `${Math.round(rgb.g * 255)}, ${Math.round(rgb.b * 255)} ` +
      `→ hue centre ${layer.params.hue_center}°` +
      (hsv.s < 0.08
        ? " (near-grey: hue is weak there — widen Hue width " +
          "or pick a saturated pixel)." : "."));
  }
  ccRenderInspector();
  return true;
}
// ---- Inspector (selected layer, all typed params by group) ----
function ccParamControl(layer, name, spec) {
  const wrap = document.createElement("div");
  wrap.className = "cc-param";
  const value = layer.params[name] !== undefined
    ? layer.params[name] : spec.default;
  const modified = JSON.stringify(value) !==
    JSON.stringify(spec.default);
  const human = name.replace(/_/g, " ");
  const controlId = "cc-p-" + layer.uid + "-" + name;
  const label = document.createElement("label");
  label.className = "cc-param-label";
  label.htmlFor = controlId;
  label.innerHTML = `${esc(human)}` +
    (modified ? ` <span class="cc-modified" ` +
      `title="Changed from default">●</span>` : "");
  wrap.appendChild(label);
  const set = (v) => {
    layer.params[name] = v;
    if (layer.effect_id === "colour.lift_gamma_gain")
      ccSyncWheels(layer);  // puck/master follow the numbers
    scheduleCcPreview();
  };
  if (spec.type === "float" || spec.type === "int") {
    const row = document.createElement("div");
    row.className = "cc-param-row";
    const range = document.createElement("input");
    range.type = "range";
    range.min = spec.min; range.max = spec.max;
    range.step = spec.step || (spec.type === "int" ? 1 : 0.01);
    range.value = value;
    range.id = controlId;
    range.dataset.focusKey = "param:" + name;
    range.setAttribute("aria-label", human);
    const number = document.createElement("input");
    number.type = "number";
    number.className = "cc-param-number";
    number.min = spec.min; number.max = spec.max;
    number.step = range.step; number.value = value;
    number.dataset.focusKey = "param:" + name + ":number";
    number.setAttribute("aria-label", human + " value");
    const clamp = (v) => {
      let n = Number(v);
      if (!Number.isFinite(n)) n = spec.default;
      n = Math.min(spec.max, Math.max(spec.min, n));
      return spec.type === "int" ? Math.round(n) : n;
    };
    range.addEventListener("input", () => {
      const v = clamp(range.value);
      number.value = v; set(v);
    });
    number.addEventListener("change", () => {
      const v = clamp(number.value);
      number.value = v; range.value = v; set(v);
    });
    row.append(range, number);
    wrap.appendChild(row);
  } else if (spec.type === "color") {
    const row = document.createElement("div");
    row.className = "cc-param-row";
    const picker = document.createElement("input");
    picker.type = "color";
    picker.value = /^#[0-9a-f]{6}$/i.test(value || "")
      ? value : "#ffffff";
    picker.id = controlId;
    picker.dataset.focusKey = "param:" + name;
    picker.setAttribute("aria-label", human);
    const hex = document.createElement("input");
    hex.className = "cc-param-hex";
    hex.value = value || "";
    hex.dataset.focusKey = "param:" + name + ":hex";
    hex.setAttribute("aria-label", human + " hex");
    picker.addEventListener("input", () => {
      hex.value = picker.value; set(picker.value); });
    hex.addEventListener("change", () => {
      if (/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(hex.value)) {
        picker.value = hex.value.length === 4
          ? "#" + [...hex.value.slice(1)].map((c) => c + c).join("")
          : hex.value;
        set(hex.value);
      } else hex.value = layer.params[name];
    });
    row.append(picker, hex);
    wrap.appendChild(row);
  } else if (spec.type === "enum") {
    const sel = document.createElement("select");
    sel.id = controlId;
    sel.dataset.focusKey = "param:" + name;
    sel.setAttribute("aria-label", human);
    sel.innerHTML = (spec.options || []).map((o) =>
      `<option value="${esc(o)}"${o === value ? " selected" : ""}>` +
      `${esc(o)}</option>`).join("");
    sel.addEventListener("change", () => set(sel.value));
    wrap.appendChild(sel);
  } else if (spec.type === "bool") {
    const check = document.createElement("label");
    check.className = "check cc-param-bool";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = !!value;
    box.id = controlId;
    box.dataset.focusKey = "param:" + name;
    box.setAttribute("aria-label", human);
    box.addEventListener("change", () => set(box.checked));
    check.append(box, document.createTextNode(
      box.checked ? "On" : "Off"));
    box.addEventListener("change", () => {
      check.lastChild.textContent = box.checked ? "On" : "Off";
    });
    wrap.appendChild(check);
  } else if (spec.type === "points") {
    wrap.appendChild(ccPointsEditor(layer, name, spec));
  } else { // text
    const input = document.createElement("input");
    input.value = value || "";
    input.id = controlId;
    input.dataset.focusKey = "param:" + name;
    input.setAttribute("aria-label", human);
    input.addEventListener("change", () => set(input.value));
    wrap.appendChild(input);
  }
  return wrap;
}
function ccPointsEditor(layer, name, spec, opts) {
  opts = opts || {};
  const box = document.createElement("div");
  box.className = "cc-points";
  const xr = spec.x_range || [0, 1], yr = spec.y_range || [0, 1];
  const points = () => {
    if (!Array.isArray(layer.params[name]))
      layer.params[name] = ccClone(spec.default) || [];
    return layer.params[name];
  };
  const canvas = document.createElement("canvas");
  canvas.width = 240; canvas.height = 120;
  canvas.className = "cc-points-canvas";
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label",
    name.replace(/_/g, " ") + " curve editor — drag points, " +
    "click empty space to add one, double-click a point to " +
    "remove it, or edit the point numbers below");
  canvas.title = "Drag points · click to add · " +
    "double-click a point to remove it";
  const rows = document.createElement("div");
  rows.className = "cc-points-rows";
  const draw = () => {
    const ctx = canvas.getContext("2d");
    const W = canvas.width, H = canvas.height;
    ctx.fillStyle = "#101018"; ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = "#ffffff22";
    for (let i = 1; i < 4; i++) {
      ctx.beginPath();
      ctx.moveTo(W * i / 4, 0); ctx.lineTo(W * i / 4, H);
      ctx.moveTo(0, H * i / 4); ctx.lineTo(W, H * i / 4);
      ctx.stroke();
    }
    const pts = [...points()].sort((a, b) => a[0] - b[0]);
    const px = (p) => [(p[0] - xr[0]) / (xr[1] - xr[0]) * W,
                       H - (p[1] - yr[0]) / (yr[1] - yr[0]) * H];
    for (const over of opts.overlay || []) {
      if (!Array.isArray(over.points) || !over.points.length)
        continue;
      ctx.strokeStyle = over.color || "#888";
      ctx.globalAlpha = 0.35; ctx.lineWidth = 1;
      ctx.beginPath();
      [...over.points].sort((a, b) => a[0] - b[0])
        .forEach((pt, i) => {
          const [x, y] = px(pt);
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
      ctx.stroke(); ctx.globalAlpha = 1;
    }
    ctx.strokeStyle = opts.color || "#08d9d6"; ctx.lineWidth = 2;
    ctx.beginPath();
    pts.forEach((p, i) => {
      const [x, y] = px(p);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.fillStyle = "#ff2e63";
    for (const p of pts) {
      const [x, y] = px(p);
      ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fill();
    }
  };
  const renderRows = () => {
    rows.innerHTML = "";
    points().forEach((p, i) => {
      const row = document.createElement("div");
      row.className = "cc-points-row";
      const mk = (axis) => {
        const input = document.createElement("input");
        input.type = "number";
        input.step = "any";
        input.value = p[axis];
        input.dataset.focusKey =
          "points:" + name + ":" + i + ":" + axis;
        input.setAttribute("aria-label",
          `${name.replace(/_/g, " ")} point ${i + 1} ` +
          `${axis === 0 ? "x" : "y"}`);
        input.addEventListener("change", () => {
          const range = axis === 0 ? xr : yr;
          let v = Number(input.value);
          if (!Number.isFinite(v)) v = p[axis];
          p[axis] = Math.min(range[1], Math.max(range[0], v));
          input.value = p[axis];
          draw(); scheduleCcPreview();
        });
        return input;
      };
      const del = document.createElement("button");
      del.type = "button"; del.textContent = "✕";
      del.dataset.focusKey = "points:" + name + ":" + i + ":del";
      del.setAttribute("aria-label",
        `Remove ${name.replace(/_/g, " ")} point ${i + 1}`);
      del.title = "Remove point";
      del.addEventListener("click", () => {
        points().splice(i, 1);
        draw(); renderRows(); scheduleCcPreview();
      });
      row.append(mk(0), mk(1), del);
      rows.appendChild(row);
    });
    const add = document.createElement("button");
    add.type = "button";
    add.dataset.focusKey = "points:" + name + ":add";
    add.setAttribute("aria-label",
      `Add ${name.replace(/_/g, " ")} point`);
    add.textContent = "+ Add point";
    add.addEventListener("click", () => {
      points().push([(xr[0] + xr[1]) / 2, (yr[0] + yr[1]) / 2]);
      draw(); renderRows(); scheduleCcPreview();
    });
    rows.appendChild(add);
    const reset = document.createElement("button");
    reset.type = "button";
    reset.dataset.focusKey = "points:" + name + ":reset";
    reset.setAttribute("aria-label",
      `Reset ${name.replace(/_/g, " ")} curve`);
    reset.textContent = "Reset curve";
    reset.addEventListener("click", () => {
      layer.params[name] = ccClone(spec.default);
      draw(); renderRows(); scheduleCcPreview();
    });
    rows.appendChild(reset);
  };
  const toData = (e) => {
    const r = canvas.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const fx = Math.min(1, Math.max(0,
      (e.clientX - r.left) / r.width));
    const fy = Math.min(1, Math.max(0,
      1 - (e.clientY - r.top) / r.height));
    return [Math.round((xr[0] + fx * (xr[1] - xr[0])) * 1000)
              / 1000,
            Math.round((yr[0] + fy * (yr[1] - yr[0])) * 1000)
              / 1000, r];
  };
  const nearest = (e) => {
    const d = toData(e);
    if (!d) return -1;
    const r = d[2];
    let best = -1, bestDist = 16;  // px grab radius
    points().forEach((pt, i) => {
      const x = r.left + (pt[0] - xr[0]) / (xr[1] - xr[0])
        * r.width;
      const y = r.top + (1 - (pt[1] - yr[0]) / (yr[1] - yr[0]))
        * r.height;
      const dist = Math.hypot(e.clientX - x, e.clientY - y);
      if (dist < bestDist) { bestDist = dist; best = i; }
    });
    return best;
  };
  canvas.addEventListener("pointerdown", (e) => {
    const d = toData(e);
    if (!d) return;
    e.preventDefault();
    let idx = nearest(e);
    if (idx < 0) {  // empty space: add, then drag the new point
      points().push([d[0], d[1]]);
      idx = points().length - 1;
      draw(); renderRows(); scheduleCcPreview();
    }
    canvas.setPointerCapture(e.pointerId);
    const move = (ev) => {
      const nd = toData(ev);
      if (!nd || !points()[idx]) return;
      points()[idx] = [nd[0], nd[1]];
      draw(); scheduleCcPreview();
    };
    const up = () => {
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerup", up);
      canvas.removeEventListener("pointercancel", up);
      points().sort((a, b) => a[0] - b[0]);
      draw(); renderRows(); scheduleCcPreview();
    };
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
  });
  canvas.addEventListener("dblclick", (e) => {
    const idx = nearest(e);
    if (idx < 0) return;
    points().splice(idx, 1);
    draw(); renderRows(); scheduleCcPreview();
  });
  box.append(canvas, rows);
  draw(); renderRows();
  return box;
}

// ---- Power windows, LUT layers, light curve (bundle 14) ----
// Pure helpers first (node-tested): window keyframe interpolation
// mirrors amvfx.effects.window_at_frame; easing mirrors
// amvfx.relight.interpolated_settings (linear/smooth per segment,
// ping-pong folds time). The window is static-keyframed, not
// tracked -- there is no tracker, and the panel says so.
const CC_WINDOW_DEFAULT = { enabled: true, shape: "ellipse",
  cx: 0.5, cy: 0.5, w: 0.5, h: 0.5, feather: 0.35, rotation: 0,
  invert: false, keyframes: [] };
function ccWindowAtFrame(win, frame) {
  if (!win) return null;
  const out = { ...CC_WINDOW_DEFAULT, ...ccClone(win) };
  const kfs = [...(out.keyframes || [])]
    .sort((a, b) => a.frame - b.frame);
  out.keyframes = kfs;
  if (!kfs.length) return out;
  const f = Math.max(0, Math.floor(Number(frame) || 0));
  const take = (kf) => {
    for (const k of ["cx", "cy", "w", "h"])
      if (kf[k] !== undefined) out[k] = kf[k];
    return out;
  };
  if (f <= kfs[0].frame) return take(kfs[0]);
  if (f >= kfs[kfs.length - 1].frame)
    return take(kfs[kfs.length - 1]);
  for (let i = 0; i + 1 < kfs.length; i++) {
    const a = kfs[i], b = kfs[i + 1];
    if (a.frame <= f && f <= b.frame) {
      const u = (f - a.frame) / (b.frame - a.frame);
      for (const k of ["cx", "cy", "w", "h"]) {
        const va = a[k] !== undefined ? a[k] : out[k];
        const vb = b[k] !== undefined ? b[k] : out[k];
        out[k] = va + (vb - va) * u;
      }
      return out;
    }
  }
  return out;
}
function relightEaseValue(easing, u) {
  const t = Math.min(1, Math.max(0, Number(u) || 0));
  return easing === "smooth" ? t * t * (3 - 2 * t) : t;
}
function relightCurveValue(state, t) {
  // state: {anim, hasMid, start, mid, end, midAt, easing, loop}
  let f = Math.min(1, Math.max(0, Number(t) || 0));
  if (!state.anim) return state.start;
  if (state.loop === "pingpong") f = 1 - Math.abs(1 - 2 * f);
  const points = [[0, state.start]];
  if (state.hasMid) points.push([
    Math.min(0.95, Math.max(0.05, state.midAt || 0.5)), state.mid]);
  points.push([1, state.end]);
  for (let i = 0; i + 1 < points.length; i++) {
    const [t0, v0] = points[i], [t1, v1] = points[i + 1];
    if (f <= t1)
      return v0 + (v1 - v0) *
        relightEaseValue(state.easing, (f - t0) / (t1 - t0));
  }
  return state.end;
}
function ccWindowPanel(layer) {
  const box = document.createElement("details");
  box.className = "cc-param-group cc-window-box";
  box.open = !!(layer.window && layer.window.enabled);
  const win = layer.window || null;
  box.innerHTML = "<summary>Power window" +
    (win && win.enabled
      ? ` <span class="cc-count">${esc(win.shape)}` +
        `${win.invert ? " · inverted" : ""}` +
        `${(win.keyframes || []).length
          ? ` · ${win.keyframes.length} keyframe(s)` : ""}</span>`
      : "") + "</summary>";
  const body = document.createElement("div");
  body.className = "cc-param-group-body";
  const note = document.createElement("p");
  note.className = "hint";
  note.textContent = "Gradient mask for this layer only — " +
    "ellipse or rectangle, feathered, combined with the layer " +
    "target. Position can be keyframed by frame (static " +
    "keyframes, interpolated); it is not tracked, so a moving " +
    "subject needs keyframes. Drag the outline on the preview.";
  body.appendChild(note);
  const ensure = () => {
    if (!layer.window) layer.window = ccClone(CC_WINDOW_DEFAULT);
    return layer.window;
  };
  const toggles = document.createElement("div");
  toggles.className = "cc-insp-toggles";
  toggles.innerHTML =
    `<label class="check"><input type="checkbox" ` +
    `class="cc-window-on" data-focus-key="window:on" ` +
    `${win && win.enabled ? "checked" : ""}> Window on</label>` +
    `<label class="check"><input type="checkbox" ` +
    `class="cc-window-invert" data-focus-key="window:invert" ` +
    `${win && win.invert ? "checked" : ""} ` +
    `${win ? "" : "disabled"}> Invert</label>`;
  toggles.querySelector(".cc-window-on")
    .addEventListener("change", (e) => {
      ensure().enabled = e.target.checked;
      ccRenderInspector(); ccSyncWindowOverlay();
      scheduleCcPreview();
    });
  toggles.querySelector(".cc-window-invert")
    .addEventListener("change", (e) => {
      ensure().invert = e.target.checked;
      ccSyncWindowOverlay(); scheduleCcPreview();
    });
  body.appendChild(toggles);
  if (win) {
    const shapeLabel = document.createElement("label");
    shapeLabel.className = "cc-param-label";
    shapeLabel.textContent = "Shape";
    const shape = document.createElement("select");
    shape.className = "cc-window-shape";
    shape.dataset.focusKey = "window:shape";
    shape.setAttribute("aria-label", "Power window shape");
    shape.innerHTML = ["ellipse", "rectangle"].map((o) =>
      `<option value="${o}"${o === win.shape ? " selected" : ""}>` +
      `${o}</option>`).join("");
    shape.addEventListener("change", () => {
      win.shape = shape.value;
      ccSyncWindowOverlay(); scheduleCcPreview();
    });
    body.append(shapeLabel, shape);
    const fields = [
      ["cx", "Centre X", -0.5, 1.5], ["cy", "Centre Y", -0.5, 1.5],
      ["w", "Width", 0.01, 2], ["h", "Height", 0.01, 2],
      ["feather", "Feather", 0, 1],
      ["rotation", "Rotation °", -180, 180]];
    for (const [name, label, lo, hi] of fields) {
      const wrap = document.createElement("div");
      wrap.className = "cc-param";
      const lab = document.createElement("label");
      lab.className = "cc-param-label";
      lab.textContent = label;
      const row = document.createElement("div");
      row.className = "cc-param-row";
      const range = document.createElement("input");
      range.type = "range"; range.min = lo; range.max = hi;
      range.step = name === "rotation" ? 1 : 0.01;
      range.value = win[name];
      range.className = "cc-window-field";
      range.dataset.windowField = name;
      range.dataset.focusKey = "window:" + name;
      range.setAttribute("aria-label", "Power window " + label);
      const num = document.createElement("input");
      num.type = "number"; num.min = lo; num.max = hi;
      num.step = range.step; num.value = win[name];
      num.className = "cc-param-number cc-window-field-num";
      num.dataset.windowField = name;
      num.dataset.focusKey = "window:" + name + ":number";
      num.setAttribute("aria-label",
                       "Power window " + label + " value");
      const set = (v) => {
        win[name] = Math.min(hi, Math.max(lo, Number(v) || 0));
        range.value = win[name]; num.value = win[name];
        ccSyncWindowOverlay(); scheduleCcPreview();
      };
      range.addEventListener("input", () => set(range.value));
      num.addEventListener("change", () => set(num.value));
      row.append(range, num);
      wrap.append(lab, row);
      body.appendChild(wrap);
    }
    const kfRow = document.createElement("div");
    kfRow.className = "cc-window-kf-row";
    const addKf = document.createElement("button");
    addKf.type = "button";
    addKf.className = "cc-window-keyframe";
    addKf.dataset.focusKey = "window:keyframe";
    addKf.textContent = "Key position at frame";
    addKf.title = "Store the current centre/size as a keyframe " +
      "at the preview frame; frames between keyframes " +
      "interpolate, ends hold";
    addKf.addEventListener("click", () => {
      const frame = ccFrame();
      const at = ccWindowAtFrame(win, frame);
      win.keyframes = (win.keyframes || [])
        .filter((k) => k.frame !== frame);
      win.keyframes.push({ frame, cx: at.cx, cy: at.cy,
                           w: at.w, h: at.h });
      win.keyframes.sort((a, b) => a.frame - b.frame);
      ccRenderInspector(); ccSyncWindowOverlay();
      scheduleCcPreview();
      ccStatus(`Power window keyframed at frame ${frame} ` +
        `(${win.keyframes.length} keyframe(s); static ` +
        "interpolation, not tracking).");
    });
    kfRow.appendChild(addKf);
    for (const kf of win.keyframes || []) {
      const chip = document.createElement("span");
      chip.className = "cc-window-kf";
      chip.innerHTML = `<b>f${kf.frame}</b> ` +
        `${Number(kf.cx).toFixed(2)}, ${Number(kf.cy).toFixed(2)}`;
      const del = document.createElement("button");
      del.type = "button"; del.textContent = "✕";
      del.setAttribute("aria-label",
        `Delete power window keyframe at frame ${kf.frame}`);
      del.addEventListener("click", () => {
        win.keyframes = win.keyframes
          .filter((k) => k.frame !== kf.frame);
        ccRenderInspector(); ccSyncWindowOverlay();
        scheduleCcPreview();
      });
      chip.appendChild(del);
      kfRow.appendChild(chip);
    }
    body.appendChild(kfRow);
  }
  box.appendChild(body);
  return box;
}
function ccSyncWindowOverlay() {
  const overlay = $("cc-window-overlay");
  const stage = $("cc-stage");
  if (!overlay || !stage) return;
  const layer = ccSelectedLayer();
  const win = layer && layer.window && layer.window.enabled
    ? ccWindowAtFrame(layer.window, ccFrame()) : null;
  if (!win) { overlay.hidden = true; return; }
  const img = $("cc-after");
  const stageRect = stage.getBoundingClientRect();
  let fit = null;
  if (img && img.naturalWidth && stageRect.width)
    fit = ccContainRect(stageRect.width, stageRect.height,
                        img.naturalWidth, img.naturalHeight);
  if (!fit) fit = { x: 0, y: 0, w: stageRect.width || 300,
                    h: stageRect.height || 200 };
  // Fit-space geometry, then map through the preview zoom the
  // same way the image transforms (centre + pan + scale).
  const z = typeof ccPreviewZoom !== "undefined"
    ? ccPreviewZoom : { scale: 1, panX: 0, panY: 0 };
  const cxPx = fit.x + win.cx * fit.w;
  const cyPx = fit.y + win.cy * fit.h;
  const zoomedCx = stageRect.width / 2 + z.panX +
    (cxPx - stageRect.width / 2) * z.scale;
  const zoomedCy = stageRect.height / 2 + z.panY +
    (cyPx - stageRect.height / 2) * z.scale;
  const wPx = win.w * fit.w * z.scale;
  const hPx = win.h * fit.h * z.scale;
  overlay.hidden = false;
  overlay.style.left = (zoomedCx - wPx / 2) + "px";
  overlay.style.top = (zoomedCy - hPx / 2) + "px";
  overlay.style.width = wPx + "px";
  overlay.style.height = hPx + "px";
  overlay.style.borderRadius = win.shape === "ellipse"
    ? "50%" : "6px";
  overlay.style.transform = win.rotation
    ? `rotate(${win.rotation}deg)` : "";
  overlay.classList.toggle("cc-window-inverted", !!win.invert);
  overlay.setAttribute("aria-valuetext",
    `${win.shape} power window centred at ` +
    `${Math.round(win.cx * 100)}%, ${Math.round(win.cy * 100)}%` +
    `${win.invert ? ", inverted" : ""}, frame ${ccFrame()}`);
  overlay.title = "Power window — drag to move, arrow keys nudge";
}
function ccWindowOverlayPointer(e) {
  // Frame fraction under the pointer, inverting letterbox + zoom.
  const stage = $("cc-stage");
  const img = $("cc-after");
  const rect = stage.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const z = typeof ccPreviewZoom !== "undefined"
    ? ccPreviewZoom : { scale: 1, panX: 0, panY: 0 };
  const fitX = rect.width / 2 +
    (e.clientX - rect.left - rect.width / 2 - z.panX) / z.scale;
  const fitY = rect.height / 2 +
    (e.clientY - rect.top - rect.height / 2 - z.panY) / z.scale;
  let fit = null;
  if (img && img.naturalWidth)
    fit = ccContainRect(rect.width, rect.height,
                        img.naturalWidth, img.naturalHeight);
  if (!fit) fit = { x: 0, y: 0, w: rect.width, h: rect.height };
  return { cx: Math.min(1.5, Math.max(-0.5,
             (fitX - fit.x) / fit.w)),
           cy: Math.min(1.5, Math.max(-0.5,
             (fitY - fit.y) / fit.h)) };
}
function ccSetWindowCentre(layer, cx, cy) {
  if (!layer || !layer.window) return;
  layer.window.cx = Math.round(cx * 1000) / 1000;
  layer.window.cy = Math.round(cy * 1000) / 1000;
  document.querySelectorAll(
    '.cc-window-field[data-window-field="cx"],' +
    '.cc-window-field-num[data-window-field="cx"]')
    .forEach((el) => { el.value = layer.window.cx; });
  document.querySelectorAll(
    '.cc-window-field[data-window-field="cy"],' +
    '.cc-window-field-num[data-window-field="cy"]')
    .forEach((el) => { el.value = layer.window.cy; });
  ccSyncWindowOverlay();
  scheduleCcPreview();
}
function initCcWindowOverlay() {
  const overlay = $("cc-window-overlay");
  if (!overlay || overlay.dataset.wired) return;
  overlay.dataset.wired = "1";
  overlay.addEventListener("pointerdown", (e) => {
    e.preventDefault(); e.stopPropagation();
    const layer = ccSelectedLayer();
    if (!layer || !layer.window) return;
    overlay.setPointerCapture(e.pointerId);
    const move = (ev) => {
      const at = ccWindowOverlayPointer(ev);
      if (at) ccSetWindowCentre(layer, at.cx, at.cy);
    };
    move(e);
    const up = () => {
      overlay.removeEventListener("pointermove", move);
      overlay.removeEventListener("pointerup", up);
      overlay.removeEventListener("pointercancel", up);
    };
    overlay.addEventListener("pointermove", move);
    overlay.addEventListener("pointerup", up);
    overlay.addEventListener("pointercancel", up);
  });
  overlay.addEventListener("click", (e) => e.stopPropagation());
  overlay.addEventListener("keydown", (e) => {
    const layer = ccSelectedLayer();
    if (!layer || !layer.window) return;
    const step = e.shiftKey ? 0.05 : 0.01;
    let { cx, cy } = ccWindowAtFrame(layer.window, ccFrame());
    if (e.key === "ArrowLeft") cx -= step;
    else if (e.key === "ArrowRight") cx += step;
    else if (e.key === "ArrowUp") cy -= step;
    else if (e.key === "ArrowDown") cy += step;
    else return;
    e.preventDefault();
    ccSetWindowCentre(layer, cx, cy);
  });
}
function ccLutPanel(layer) {
  const box = document.createElement("details");
  box.className = "cc-param-group cc-lut-box";
  box.open = true;
  box.innerHTML = "<summary>LUT table</summary>";
  const body = document.createElement("div");
  body.className = "cc-param-group-body";
  const info = document.createElement("p");
  info.className = "hint cc-lut-info";
  info.textContent = layer.lut
    ? `${layer.lut.name} — ${layer.lut.size}³ table` +
      (layer.lut.domain_min !== undefined ||
       layer.lut.domain_max !== undefined
        ? `, domain ${layer.lut.domain_min ?? 0}…` +
          `${layer.lut.domain_max ?? 1}` : "") +
      ". The table rides on this layer, so saved stacks and " +
      "presets stay self-contained."
    : "No .cube table on this layer yet — it renders identity " +
      "until you import one.";
  body.appendChild(info);
  const row = document.createElement("div");
  row.className = "cc-lut-row";
  const pick = document.createElement("button");
  pick.type = "button";
  pick.className = "cc-lut-pick";
  pick.dataset.focusKey = "lut:pick";
  pick.textContent = layer.lut ? "Replace .cube…" : "Import .cube…";
  pick.addEventListener("click", () => {
    const file = $("cc-lut-file");
    if (file) { file.dataset.targetUid = layer.uid; file.click(); }
  });
  row.appendChild(pick);
  if (layer.lut) {
    const clear = document.createElement("button");
    clear.type = "button";
    clear.className = "cc-lut-clear";
    clear.dataset.focusKey = "lut:clear";
    clear.textContent = "Clear table";
    clear.addEventListener("click", () => {
      delete layer.lut;
      ccRenderInspector(); scheduleCcPreview();
      ccStatus("LUT table cleared — the layer renders " +
        "identity until a .cube is imported.");
    });
    row.appendChild(clear);
  }
  body.appendChild(row);
  box.appendChild(body);
  return box;
}
async function ccImportLutFile(file, targetUid) {
  if (!file) return;
  let text;
  try { text = await file.text(); }
  catch (e) {
    ccStatus("Could not read that file: " + e.message);
    return;
  }
  const name = file.name.replace(/\.cube$/i, "");
  const r = await api("POST", "/api/effects/lut",
    { action: "parse", text, name })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.lut) {
    ccStatus("LUT import failed: " +
      ((r && r.error) || "no table returned"));
    showToast("LUT import failed: " +
      ((r && r.error) || "no table returned"), "error");
    return;
  }
  let layer = ccStack.find((l) => l.uid === targetUid) ||
    ccSelectedLayer();
  if (!layer || layer.effect_id !== "colour.lut" || layer.lut) {
    layer = ccNewLayer("colour.lut", {}, r.lut.name);
    if (!layer) {
      ccStatus("LUT effect is not in the registry yet — " +
        "reload Color Correction and retry.");
      return;
    }
    ccStack.push(layer);
  }
  layer.lut = r.lut;
  layer.name = r.lut.name;
  ccSelected = layer.uid;
  ccRenderChain(); ccRenderInspector(); ccSyncWindowOverlay();
  scheduleCcPreview();
  ccStatus(`Imported LUT “${r.lut.name}” (${r.lut.size}³) as ` +
    "a layer — strength, window, target and blend apply as " +
    "for any layer.");
  showToast(`Imported LUT “${r.lut.name}”`, "success");
}
async function ccExportCube() {
  if (!ccStack.some((l) => l.enabled && l.opacity > 0)) {
    ccStatus("Add a colour tool or look first — an empty chain " +
      "bakes to an identity LUT, which is not exported.");
    return;
  }
  const size = Number(($("cc-lut-size") || {}).value || 33);
  const title = ($("cc-preset-name").value || "").trim() ||
    "AMVFX grade";
  const r = await api("POST", "/api/effects/lut",
    { action: "export", stack: ccSerializeStack(), size, title })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.cube) {
    ccStatus("Export .cube failed: " +
      ((r && r.error) || "no LUT returned"));
    showToast("Export .cube failed: " +
      ((r && r.error) || "no LUT returned"), "error");
    return;
  }
  const blob = new Blob([r.cube], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = r.filename || "amvfx-grade.cube";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
  ccStatus(`Exported ${r.filename} — ${r.size}³ LUT baked ` +
    `from ${r.layers} colour layer(s) through the same engine ` +
    "as the preview.");
  showToast(`Exported ${r.filename}`, "success");
}
// ---- Relight light-animation curve editor (mini) ----
function relightCurveState() {
  const num = (id, fallback) => {
    const el = $(id);
    const v = el ? Number(el.value) : NaN;
    return Number.isFinite(v) ? v : fallback;
  };
  const entry = typeof relAnimEntry === "function"
    ? relAnimEntry(relAnimSelected) : null;
  return {
    anim: !!($("rel-anim") && $("rel-anim").checked) &&
      !!(entry && entry.on),
    light: relAnimSelected,
    hasMid: !!($("rel-mid") && $("rel-mid").checked),
    start: typeof relAnimBase === "function"
      ? relAnimBase(relAnimSelected).intensity
      : num("rel-int", 1.4),
    mid: num("rel-mid-int", 2),
    end: num("rel-end-int", 1.4),
    midAt: num("rel-mid-at", 0.5),
    easing: ($("rel-easing") || {}).value || "smooth",
    loop: ($("rel-anim-loop") || {}).value || "once",
  };
}
function drawRelightCurve() {
  const canvas = $("rel-curve");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const W = canvas.width, H = canvas.height;
  const padL = 34, padR = 12, padT = 14, padB = 22;
  const state = relightCurveState();
  const values = [state.start, state.end,
                  ...(state.hasMid && state.anim ? [state.mid] : [])];
  let lo = Math.min(...values), hi = Math.max(...values);
  if (hi - lo < 0.2) { lo -= 0.1; hi += 0.1; }
  const pad = (hi - lo) * 0.15;
  lo -= pad; hi += pad;
  const X = (t) => padL + t * (W - padL - padR);
  const Y = (v) => padT + (1 - (v - lo) / (hi - lo)) *
    (H - padT - padB);
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#101018";
  ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.fillStyle = "rgba(255,255,255,0.65)";
  ctx.lineWidth = 1;
  ctx.font = "10px system-ui, sans-serif";
  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    ctx.beginPath(); ctx.moveTo(X(t), padT);
    ctx.lineTo(X(t), H - padB); ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillText(t === 0 ? "start" : t === 1 ? "end"
      : Math.round(t * 100) + "%", X(t), H - 8);
  }
  ctx.textAlign = "right";
  ctx.fillText(hi.toFixed(2), padL - 4, padT + 8);
  ctx.fillText(lo.toFixed(2), padL - 4, H - padB);
  // Easing curve: key intensity through start/mid/end.
  ctx.strokeStyle = state.anim ? "#ffcc66" : "rgba(255,204,102,0.4)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let i = 0; i <= 96; i++) {
    const t = i / 96;
    const x = X(t), y = Y(relightCurveValue(state, t));
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
  const marker = (t, v, label, colour) => {
    ctx.fillStyle = colour;
    ctx.beginPath();
    ctx.arc(X(t), Y(v), 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.85)";
    ctx.textAlign = "center";
    ctx.fillText(label, X(t), Y(v) - 10);
  };
  marker(0, state.start, state.start.toFixed(2), "#ffd9a0");
  if (state.anim && state.hasMid) {
    const at = state.loop === "pingpong"
      ? state.midAt / 2 : state.midAt;
    marker(at, state.mid, "mid " + state.mid.toFixed(2), "#66ccff");
    if (state.loop === "pingpong")
      marker(1 - state.midAt / 2, state.mid, "", "#66ccff");
  }
  if (state.anim)
    marker(1, state.loop === "pingpong" ? state.start : state.end,
           (state.loop === "pingpong"
             ? state.start : state.end).toFixed(2), "#ff8899");
  const readout = $("rel-curve-readout");
  if (readout) readout.textContent = state.anim
    ? `${state.light} · ${state.easing} easing` +
      (state.hasMid
        ? ` · mid at ${Math.round(state.midAt * 100)}%` : "") +
      (state.loop === "pingpong" ? " · ping-pong" : "")
    : `animation off for ${state.light} — tick “Animate ` +
      "this light” to use the curve";
  canvas.setAttribute("aria-valuetext", readout
    ? readout.textContent : "");
}
function initRelightCurve() {
  initRelAnimControls();
  const canvas = $("rel-curve");
  if (!canvas || canvas.dataset.wired) return;
  canvas.dataset.wired = "1";
  const ids = ["rel-anim", "rel-int", "rel-end-int", "rel-mid",
    "rel-mid-at", "rel-mid-int", "rel-easing", "rel-anim-loop"];
  for (const id of ids) {
    const el = $(id);
    if (!el) continue;
    el.addEventListener("input", drawRelightCurve);
    el.addEventListener("change", drawRelightCurve);
  }
  const setMidAt = (fraction) => {
    const state = relightCurveState();
    if (!state.anim || !state.hasMid) return false;
    let at = state.loop === "pingpong" ? fraction * 2 : fraction;
    at = Math.min(0.95, Math.max(0.05, Math.round(at * 20) / 20));
    const slider = $("rel-mid-at");
    if (!slider || Number(slider.value) === at) return true;
    slider.value = at;
    slider.dispatchEvent(new Event("input"));
    drawRelightCurve();
    return true;
  };
  canvas.addEventListener("pointerdown", (e) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    const padL = 34 / canvas.width * rect.width;
    const padR = 12 / canvas.width * rect.width;
    const fraction = (e.clientX - rect.left - padL) /
      (rect.width - padL - padR);
    if (!setMidAt(fraction)) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    const move = (ev) => setMidAt(
      (ev.clientX - rect.left - padL) /
      (rect.width - padL - padR));
    const up = () => {
      canvas.removeEventListener("pointermove", move);
      canvas.removeEventListener("pointerup", up);
      canvas.removeEventListener("pointercancel", up);
    };
    canvas.addEventListener("pointermove", move);
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
  });
  canvas.addEventListener("keydown", (e) => {
    const state = relightCurveState();
    if (!state.anim || !state.hasMid) return;
    const step = e.shiftKey ? 0.1 : 0.05;
    let at = state.midAt;
    if (e.key === "ArrowLeft") at -= step;
    else if (e.key === "ArrowRight") at += step;
    else return;
    e.preventDefault();
    const slider = $("rel-mid-at");
    slider.value = Math.min(0.95, Math.max(0.05, at));
    slider.dispatchEvent(new Event("input"));
    drawRelightCurve();
  });
  drawRelightCurve();
}

function ccRenderInspector() {
  const host = $("cc-inspector");
  if (!host) return;
  const focusKey = captureFocusKey(host);
  host.innerHTML = "";
  const layer = ccSelectedLayer();
  if (!layer) {
    host.innerHTML = "<p class='hint'>Select a layer in the " +
      "chain — or add a tool / look — and every setting for " +
      "that effect appears here, grouped.</p>";
    if (typeof restorePanelStates === "function")
      restorePanelStates(host);
    restoreFocusKey(host, focusKey);
    return;
  }
  if (ccIsGroup(layer)) {
    const head = document.createElement("div");
    head.className = "cc-insp-head";
    head.innerHTML =
      `<input class="cc-insp-name" value="${esc(layer.name)}" ` +
      `data-focus-key="insp:name" aria-label="Group name" ` +
      `maxlength="120">` +
      `<div class="cc-layer-meta"><span class="pill">` +
      `📁 Group · ${ccEffectLayers(layer.children).length} ` +
      `layer(s)</span></div>` +
      `<p class="hint">Children render as a sub-stack; the ` +
      `folder strength/blend composites the result. Drag ` +
      `layers onto the folder card to add them; tools added ` +
      `while the group is selected land inside it.</p>`;
    head.querySelector(".cc-insp-name")
      .addEventListener("change", (e) => {
        layer.name = e.target.value.trim() || "Group";
        e.target.value = layer.name;
        ccNoteEdit(); ccRenderChain();
      });
    host.appendChild(head);
    const box = document.createElement("details");
    box.className = "cc-param-group"; box.open = true;
    box.innerHTML = "<summary>Group</summary>";
    const body = document.createElement("div");
    body.className = "cc-param-group-body";
    const strengthLabel = document.createElement("label");
    strengthLabel.className = "cc-param-label";
    strengthLabel.textContent = "Folder strength / opacity";
    const strength = document.createElement("input");
    strength.type = "range"; strength.min = 0;
    strength.max = 1; strength.step = 0.01;
    strength.value = layer.opacity;
    strength.className = "cc-insp-opacity";
    strength.dataset.focusKey = "insp:strength";
    strength.setAttribute("aria-label", "Group strength");
    strength.addEventListener("input", () => {
      layer.opacity = Number(strength.value);
      scheduleCcPreview();
    });
    strength.addEventListener("change", ccRenderChain);
    const blendLabel = document.createElement("label");
    blendLabel.className = "cc-param-label";
    blendLabel.textContent = "Blend mode";
    const blend = document.createElement("select");
    blend.className = "cc-insp-blend";
    blend.dataset.focusKey = "insp:blend";
    blend.setAttribute("aria-label", "Group blend mode");
    blend.innerHTML = ccBlendModes.map((m) =>
      `<option value="${esc(m)}"${m === layer.blend
        ? " selected" : ""}>${esc(m)}</option>`).join("");
    blend.addEventListener("change", () => {
      layer.blend = blend.value;
      ccRenderChain(); scheduleCcPreview();
    });
    const toggles = document.createElement("div");
    toggles.className = "cc-insp-toggles";
    toggles.innerHTML =
      `<label class="check"><input type="checkbox" ` +
      `class="cc-insp-on" data-focus-key="insp:on" ` +
      `${layer.enabled ? "checked" : ""}> Enabled</label>` +
      `<label class="check"><input type="checkbox" ` +
      `class="cc-insp-lock" data-focus-key="insp:lock" ` +
      `${layer.locked ? "checked" : ""}> Locked</label>` +
      `<button type="button" class="cc-insp-ungroup" ` +
      `data-focus-key="insp:ungroup">Ungroup</button>`;
    toggles.querySelector(".cc-insp-on")
      .addEventListener("change", (e) => {
        layer.enabled = e.target.checked;
        ccRenderChain(); scheduleCcPreview();
      });
    toggles.querySelector(".cc-insp-lock")
      .addEventListener("change", (e) => {
        layer.locked = e.target.checked;
        ccRenderChain();
      });
    toggles.querySelector(".cc-insp-ungroup")
      .addEventListener("click", ccUngroupSelected);
    body.append(strengthLabel, strength, blendLabel, blend,
                toggles);
    // Move an existing top-level layer into this group
    // (keyboard route for the drag-onto-folder gesture).
    const candidates = ccStack.filter(
      (l) => l.uid !== layer.uid);
    if (candidates.length) {
      const moveLabel = document.createElement("label");
      moveLabel.className = "cc-param-label";
      moveLabel.textContent = "Move layer into this group";
      const moveRow = document.createElement("div");
      moveRow.className = "cc-group-move-row";
      const select = document.createElement("select");
      select.className = "cc-group-move-select";
      select.dataset.focusKey = "insp:move-into";
      select.setAttribute("aria-label",
        "Layer to move into this group");
      select.innerHTML = candidates.map((l) =>
        `<option value="${esc(l.uid)}">` +
        `${ccIsGroup(l) ? "📁 " : ""}${esc(l.name)}</option>`)
        .join("");
      const moveBtn = document.createElement("button");
      moveBtn.type = "button"; moveBtn.textContent = "Move in";
      moveBtn.dataset.focusKey = "insp:move-into-btn";
      moveBtn.addEventListener("click", () =>
        ccMoveLayerIntoGroup(select.value, layer.uid));
      moveRow.append(select, moveBtn);
      body.append(moveLabel, moveRow);
    }
    box.appendChild(body);
    host.appendChild(box);
    if (typeof restorePanelStates === "function")
      restorePanelStates(host);
    restoreFocusKey(host, focusKey);
    return;
  }
  const desc = ccDescriptor(layer.effect_id) || {};
  const head = document.createElement("div");
  head.className = "cc-insp-head";
  head.innerHTML =
    `<input class="cc-insp-name" value="${esc(layer.name)}" ` +
    `data-focus-key="insp:name" ` +
    `aria-label="Layer name" maxlength="120">` +
    `<div class="cc-layer-meta">` +
    `<span class="cc-stage-chip cc-stage-` +
    `${esc(String(desc.stage || "").toLowerCase())}">` +
    `${esc(desc.stage || "")}</span>` +
    `<span class="pill">${esc(desc.category || "")}</span>` +
    `<span class="pill">${esc(layer.effect_id)}</span>` +
    ((desc.needs || []).length
      ? `<span class="pill">needs ${esc(desc.needs.join("+"))}</span>`
      : "") + `</div>` +
    (desc.preview_note
      ? `<p class="hint">${esc(desc.preview_note)}</p>` : "");
  head.querySelector(".cc-insp-name")
    .addEventListener("change", (e) => {
      layer.name = e.target.value.trim() || desc.label;
      e.target.value = layer.name;
      ccNoteEdit();
      ccRenderChain();
    });
  host.appendChild(head);
  const layerBox = document.createElement("details");
  layerBox.className = "cc-param-group";
  layerBox.open = true;
  layerBox.innerHTML = "<summary>Layer</summary>";
  const layerBody = document.createElement("div");
  layerBody.className = "cc-param-group-body";
  const targetLabel = document.createElement("label");
  targetLabel.className = "cc-param-label";
  targetLabel.textContent = "Target";
  const target = document.createElement("select");
  target.className = "cc-target";
  target.dataset.focusKey = "insp:target";
  target.setAttribute("aria-label", "Layer target");
  target.innerHTML = ccTargets.map((t) =>
    `<option value="${esc(t)}"${t === layer.target ? " selected" : ""}>` +
    `${esc(t)}</option>`).join("");
  target.addEventListener("change", () => {
    layer.target = target.value;
    ccRenderChain(); scheduleCcPreview();
  });
  const strengthLabel = document.createElement("label");
  strengthLabel.className = "cc-param-label";
  strengthLabel.textContent = "Strength / opacity";
  const strengthRow = document.createElement("div");
  strengthRow.className = "cc-param-row";
  const strength = document.createElement("input");
  strength.type = "range"; strength.min = 0; strength.max = 1;
  strength.step = 0.01; strength.value = layer.opacity;
  strength.className = "cc-insp-opacity";
  strength.dataset.focusKey = "insp:strength";
  strength.setAttribute("aria-label", "Layer strength");
  const strengthNum = document.createElement("input");
  strengthNum.type = "number"; strengthNum.min = 0;
  strengthNum.max = 1; strengthNum.step = 0.01;
  strengthNum.className = "cc-param-number cc-insp-opacity-num";
  strengthNum.dataset.focusKey = "insp:strength-num";
  strengthNum.value = layer.opacity;
  strengthNum.setAttribute("aria-label", "Layer strength value");
  strength.addEventListener("input", () => {
    layer.opacity = Number(strength.value);
    strengthNum.value = layer.opacity;
    scheduleCcPreview();
  });
  strength.addEventListener("change", ccRenderChain);
  strengthNum.addEventListener("change", () => {
    layer.opacity = Math.min(1, Math.max(0,
      Number(strengthNum.value) || 0));
    strength.value = layer.opacity;
    strengthNum.value = layer.opacity;
    ccRenderChain(); scheduleCcPreview();
  });
  strengthRow.append(strength, strengthNum);
  const blendLabel = document.createElement("label");
  blendLabel.className = "cc-param-label";
  blendLabel.textContent = "Blend mode";
  const blend = document.createElement("select");
  blend.className = "cc-insp-blend";
  blend.dataset.focusKey = "insp:blend";
  blend.setAttribute("aria-label", "Layer blend mode");
  blend.innerHTML = ccBlendModes.map((m) =>
    `<option value="${esc(m)}"${m === layer.blend ? " selected" : ""}>` +
    `${esc(m)}</option>`).join("");
  blend.addEventListener("change", () => {
    layer.blend = blend.value;
    ccRenderChain(); scheduleCcPreview();
  });
  const toggles = document.createElement("div");
  toggles.className = "cc-insp-toggles";
  toggles.innerHTML =
    `<label class="check"><input type="checkbox" class="cc-insp-on" ` +
    `data-focus-key="insp:on" ` +
    `${layer.enabled ? "checked" : ""}> Enabled</label>` +
    `<label class="check"><input type="checkbox" ` +
    `class="cc-insp-lock" data-focus-key="insp:lock" ` +
    `${layer.locked ? "checked" : ""}> Locked</label>` +
    `<button type="button" class="cc-insp-reset" ` +
    `data-focus-key="insp:reset">Reset settings</button>`;
  toggles.querySelector(".cc-insp-on")
    .addEventListener("change", (e) => {
      layer.enabled = e.target.checked;
      ccRenderChain(); scheduleCcPreview();
    });
  toggles.querySelector(".cc-insp-lock")
    .addEventListener("change", (e) => {
      layer.locked = e.target.checked;
      ccRenderChain();
    });
  toggles.querySelector(".cc-insp-reset")
    .addEventListener("click", () => {
      layer.params = ccDefaultParams(desc);
      ccRenderInspector(); scheduleCcPreview();
    });
  layerBody.append(targetLabel, target, strengthLabel,
                   strengthRow, blendLabel, blend, toggles);
  layerBox.appendChild(layerBody);
  host.appendChild(layerBox);
  if (layer.effect_id === "colour.lut")
    host.appendChild(ccLutPanel(layer));
  host.appendChild(ccWindowPanel(layer));
  // Production panels (bundle 9) above the numeric groups.
  if (layer.effect_id === "colour.lift_gamma_gain")
    host.appendChild(ccWheelsPanel(layer));
  if (layer.effect_id === "colour.qualifier")
    host.appendChild(ccQualifierPanel(layer));
  if (layer.effect_id === "colour.curves") {
    host.appendChild(ccChannelEditor(layer, "Curves", [
      { name: "master", label: "RGB", color: "#e8e8f0" },
      { name: "red", label: "R", color: "#ff5566" },
      { name: "green", label: "G", color: "#55ff88" },
      { name: "blue", label: "B", color: "#5599ff" },
    ]));
    if (typeof restorePanelStates === "function")
      restorePanelStates(host);
    restoreFocusKey(host, focusKey);
    return;
  }
  if (layer.effect_id === "colour.hue_vs") {
    host.appendChild(ccChannelEditor(layer, "Hue curves", [
      { name: "sat_points", label: "Hue vs Sat",
        color: "#ffcc66" },
      { name: "lum_points", label: "Hue vs Lum",
        color: "#66ccff" },
    ]));
    if (typeof restorePanelStates === "function")
      restorePanelStates(host);
    restoreFocusKey(host, focusKey);
    return;
  }
  const groups = new Map();
  for (const [name, spec] of Object.entries(desc.params || {})) {
    const group = spec.group || "Effect";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push([name, spec]);
  }
  for (const [group, params] of groups) {
    const box = document.createElement("details");
    box.className = "cc-param-group";
    box.open = true;
    const modified = params.filter(([name, spec]) =>
      JSON.stringify(layer.params[name]) !==
      JSON.stringify(spec.default)).length;
    box.innerHTML = `<summary>${esc(group)} ` +
      `<span class="cc-count">${params.length}</span>` +
      (modified ? ` <span class="cc-group-badge">` +
        `${modified} changed</span>` : "") + `</summary>`;
    const body = document.createElement("div");
    body.className = "cc-param-group-body";
    for (const [name, spec] of params)
      body.appendChild(ccParamControl(layer, name, spec));
    box.appendChild(body);
    host.appendChild(box);
  }
  if (typeof restorePanelStates === "function")
      restorePanelStates(host);
    restoreFocusKey(host, focusKey);
}
// ---- Node-graph chain view + gallery stills (bundle 15) ----
// Node view is the same chain, drawn left -> right as nodes
// (Input -> layers -> Output): click selects (inspector follows),
// drag reorders through the same ccHandleDrop as cards, tools
// drop onto a node to insert there. The stage filter dims
// non-matching nodes instead of hiding them -- hiding a node
// would lie about the signal path.
function ccSetChainView(view, save) {
  ccChainView = view === "nodes" ? "nodes" : "cards";
  const cards = $("cc-view-cards"), nodes = $("cc-view-nodes");
  if (cards) cards.setAttribute("aria-pressed",
    String(ccChainView === "cards"));
  if (nodes) nodes.setAttribute("aria-pressed",
    String(ccChainView === "nodes"));
  ccRenderChain();
  if (save !== false) {
    if (state.settings) state.settings.cc_chain_view = ccChainView;
    saveSettings({ cc_chain_view: ccChainView }).catch(() => {});
  }
}
function ccRenderNodeGraph(chain) {
  const graph = document.createElement("div");
  graph.className = "cc-nodegraph";
  graph.setAttribute("role", "list");
  graph.setAttribute("aria-label",
    "Node graph — layers in execution order, left to right");
  const link = () => {
    const el = document.createElement("span");
    el.className = "cc-node-link";
    el.setAttribute("aria-hidden", "true");
    el.textContent = "→";
    return el;
  };
  const terminal = (label, sub) => {
    const el = document.createElement("div");
    el.className = "cc-node cc-node-terminal";
    el.innerHTML = `<span class="cc-node-name">${label}</span>` +
      `<span class="cc-node-meta">${sub}</span>` +
      `<span class="cc-node-port ${label === "Input"
        ? "cc-node-port-out" : "cc-node-port-in"}"
        aria-hidden="true"></span>`;
    return el;
  };
  graph.appendChild(terminal("Input", "job frame"));
  if (!ccStack.length) {
    graph.appendChild(link());
    const empty = document.createElement("div");
    empty.className = "cc-chain-empty";
    empty.textContent = "Chain empty — click or drag a tool, " +
      "or pick a look; nodes appear here in execution order.";
    graph.appendChild(empty);
  }
  ccStack.forEach((layer, idx) => {
    const desc = ccDescriptor(layer.effect_id) || {};
    graph.appendChild(link());
    const node = document.createElement("div");
    const dimmed = ccStageFilter !== "All" &&
      (ccIsGroup(layer)
        ? !ccGroupMatchesFilter(layer)
        : desc.stage !== ccStageFilter);
    node.className = "cc-node" +
      (layer.uid === ccSelected ? " selected" : "") +
      (layer.enabled ? "" : " bypassed") +
      (layer.locked ? " locked" : "") +
      (dimmed ? " cc-node-dim" : "");
    node.draggable = !layer.locked;
    node.dataset.uid = layer.uid;
    node.setAttribute("role", "listitem");
    node.setAttribute("aria-label",
      `Node ${idx + 1} of ${ccStack.length}: ${layer.name}, ` +
      (ccIsGroup(layer)
        ? `group of ${ccEffectLayers(layer.children).length} ` +
          "layer(s), "
        : `${desc.stage || ""} stage, target ` +
          `${layer.target}, `) +
      `${layer.enabled ? "on" : "bypassed"}` +
      `${layer.locked ? ", locked" : ""}` +
      `${dimmed ? `, outside the ${ccStageFilter} filter` : ""}` +
      `${layer.uid === ccSelected ? ", selected" : ""}`);
    node.innerHTML =
      `<span class="cc-node-port cc-node-port-in" ` +
      `aria-hidden="true"></span>` +
      `<button type="button" class="cc-node-name" ` +
      `data-focus-key="${esc(layer.uid)}:name"` +
      (layer.uid === ccSelected ? ` aria-current="true"` : "") +
      ` aria-label="Select node ${idx + 1}: ` +
      `${esc(layer.name)}">${idx + 1}. ` +
      `${ccIsGroup(layer) ? "📁 " : ""}` +
      `${esc(layer.name)}</button>` +
      `<span class="cc-node-meta">` +
      (ccIsGroup(layer)
        ? `<span class="pill">Group · ` +
          `${ccEffectLayers(layer.children).length} ` +
          `layer(s)</span> `
        : `<span class="cc-stage-chip cc-stage-` +
          `${esc(String(desc.stage || "").toLowerCase())}">` +
          `${esc(desc.stage || "")}</span> ` +
          `${esc(layer.target)} · `) +
      `${Math.round(layer.opacity * 100)}%` +
      `${layer.locked ? " · 🔒" : ""}</span>` +
      `<button type="button" class="cc-node-bypass" ` +
      `data-focus-key="${esc(layer.uid)}:bypass" ` +
      `aria-pressed="${layer.enabled}" ` +
      `aria-label="${layer.enabled ? "Bypass" : "Enable"} ` +
      `node ${esc(layer.name)}">` +
      `${layer.enabled ? "On" : "Bypassed"}</button>` +
      `<span class="cc-node-port cc-node-port-out" ` +
      `aria-hidden="true"></span>`;
    node.addEventListener("click", () =>
      ccSelectLayer(layer.uid));
    node.querySelector(".cc-node-bypass")
      .addEventListener("click", (e) => {
        e.stopPropagation();
        ccToggleLayer(layer.uid);
      });
    node.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/plain", JSON.stringify(
        { kind: "cc-layer", uid: layer.uid }));
      e.dataTransfer.effectAllowed = "move";
    });
    node.addEventListener("dragover", (e) => {
      e.preventDefault();
      node.classList.add("drop-target");
    });
    node.addEventListener("dragleave", () =>
      node.classList.remove("drop-target"));
    node.addEventListener("drop", (e) => {
      e.preventDefault();
      e.stopPropagation();
      node.classList.remove("drop-target");
      if (ccIsGroup(layer)) {
        let data = null;
        try {
          data = JSON.parse(
            e.dataTransfer.getData("text/plain"));
        } catch (err) { data = null; }
        if (data && data.kind === "cc-layer" &&
            data.uid !== layer.uid) {
          ccMoveLayerIntoGroup(data.uid, layer.uid);
          return;
        }
      }
      ccHandleDrop(e, idx);
    });
    graph.appendChild(node);
  });
  graph.appendChild(link());
  graph.appendChild(terminal("Output", "preview / render"));
  chain.appendChild(graph);
  if (ccStageFilter !== "All" && ccStack.length) {
    const note = document.createElement("p");
    note.className = "hint cc-node-filter-note";
    note.textContent = `Nodes outside the ${ccStageFilter} ` +
      "stage are dimmed, not hidden — the signal still runs " +
      "through every node left to right.";
    chain.appendChild(note);
  }
}
// Gallery stills: grabbed frames copied into ~/.amvfx/stills by
// the engine; compare wipes a still against the live preview.
let ccStills = [], ccStillCompareId = "";
const ccStillUrls = new Map();
function galleryStatus(msg) {
  const el = $("cc-gallery-status");
  if (el) el.textContent = msg;
}
async function loadGalleryStills() {
  const r = await api("GET", "/api/gallery/stills")
    .catch((e) => ({ error: e.message }));
  if (!r || r.error) {
    galleryStatus("Gallery unavailable: " +
      ((r && r.error) || "no reply"));
    return false;
  }
  ccStills = r.stills || [];
  renderGalleryStills();
  if (r.warnings && r.warnings.length)
    galleryStatus(r.warnings.join(" · "));
  return true;
}
function renderGalleryStills() {
  const list = $("cc-gallery-list");
  if (!list) return;
  const host = list.closest(".cc-gallery") || list;
  const focusKey = captureFocusKey(host);
  $("cc-gallery-count").textContent = ccStills.length
    ? `${ccStills.length} still(s) saved` : "";
  list.innerHTML = "";
  if (!ccStills.length) {
    list.innerHTML = "<p class='hint'>No stills yet — " +
      "Grab still saves this graded frame (or Grab still to " +
      "gallery in Relight); stills survive restarts and " +
      "updates.</p>";
    restoreFocusKey(host, focusKey);
    return;
  }
  for (const still of ccStills) {
    const card = document.createElement("div");
    card.className = "cc-still-card" +
      (still.id === ccStillCompareId ? " comparing" : "");
    card.setAttribute("role", "listitem");
    card.dataset.stillId = still.id;
    const meta = `${still.source === "relight" ? "Relight"
        : still.source === "reference" ? "Reference"
        : "Color Correction"} · frame ` +
      `${(still.frame || 0) + 1}` +
      (still.layers != null ? ` · ${still.layers} layer(s)` : "") +
      (still.created_at ? ` · ${still.created_at}` : "");
    card.innerHTML =
      `<img alt="" loading="lazy" decoding="async">` +
      `<span class="cc-still-name">${esc(still.name)}</span>` +
      `<span class="cc-still-meta">${esc(meta)}</span>`;
    const img = card.querySelector("img");
    if (ccStillUrls.has(still.id))
      img.src = ccStillUrls.get(still.id);
    else fileUrl(still.path).then((url) => {
      ccStillUrls.set(still.id, url);
      img.src = url;
    }).catch(() => {});
    const row = document.createElement("span");
    row.className = "cc-still-actions";
    const compare = document.createElement("button");
    compare.type = "button";
    compare.textContent = still.id === ccStillCompareId
      ? "Comparing" : "Wipe vs live";
    compare.dataset.focusKey = "still:" + still.id + ":compare";
    compare.setAttribute("aria-pressed",
      String(still.id === ccStillCompareId));
    compare.setAttribute("aria-label",
      `Wipe-compare still ${still.name} against the live preview`);
    compare.addEventListener("click", () =>
      setStillCompare(still.id === ccStillCompareId
        ? null : still));
    const del = document.createElement("button");
    del.type = "button";
    del.textContent = "Delete";
    del.dataset.focusKey = "still:" + still.id + ":delete";
    del.setAttribute("aria-label",
      `Delete still ${still.name} from the gallery`);
    del.addEventListener("click", () => deleteStill(still));
    const match = document.createElement("button");
    match.type = "button";
    match.textContent = "Match to still";
    match.dataset.focusKey = "still:" + still.id + ":match";
    match.setAttribute("aria-label",
      `Estimate a shot match toward still ${still.name} ` +
      "(white balance, exposure, saturation estimate)");
    match.title = "Estimate white balance / exposure / " +
      "saturation toward this still (overall colour " +
      "statistics — an estimate, added as editable layers)";
    match.addEventListener("click", () => matchToStill(still));
    row.appendChild(compare);
    row.appendChild(match);
    row.appendChild(del);
    card.appendChild(row);
    list.appendChild(card);
  }
  restoreFocusKey(host, focusKey);
}
async function setStillCompare(still) {
  const overlay = $("cc-still-overlay");
  const label = $("cc-still-label");
  const wipe = $("cc-still-wipe");
  const clear = $("cc-still-clear");
  ccStillCompareId = still ? still.id : "";
  if (!still) {
    overlay.hidden = true;
    overlay.removeAttribute("src");
    label.hidden = true;
    wipe.disabled = true;
    clear.disabled = true;
    renderGalleryStills();
    galleryStatus("Still compare cleared — live preview only.");
    return;
  }
  overlay.src = await fileUrl(still.path);
  overlay.hidden = false;
  $("cc-empty").hidden = true;
  label.hidden = false;
  label.textContent = `Still: ${still.name} | live →`;
  wipe.disabled = false;
  clear.disabled = false;
  applyStillWipe();
  if (typeof ccZoomCtl !== "undefined" && ccZoomCtl)
    ccZoomCtl.apply();
  renderGalleryStills();
  galleryStatus(`Wiping “${still.name}” against the live ` +
    "preview — drag Wipe; the chain is unchanged.");
}
function applyStillWipe() {
  const overlay = $("cc-still-overlay");
  const wipe = $("cc-still-wipe");
  const label = $("cc-still-label");
  if (!overlay || overlay.hidden) return;
  const v = Math.min(100, Math.max(0, Number(wipe.value) || 0));
  overlay.style.clipPath = `inset(0 ${100 - v}% 0 0)`;
  if (label) label.style.left = v + "%";
}
async function deleteStill(still) {
  if (!confirm(`Delete still “${still.name}” from the ` +
               "gallery? The image file is removed too."))
    return;
  const r = await api("POST", "/api/gallery/stills",
    { action: "delete", id: still.id })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error) {
    galleryStatus("Delete failed: " +
      ((r && r.error) || "no reply"));
    return;
  }
  ccStillUrls.delete(still.id);
  ccStills = r.stills || [];
  if (ccShotMatchStillId === still.id) ccShotMatchStillId = "";
  if (ccStillCompareId === still.id) await setStillCompare(null);
  renderGalleryStills();
  galleryStatus(`Deleted still “${still.name}”.`);
}
// Shot matching (bundle 16): estimate WB/exposure/saturation
// toward a gallery still. The engine measures the chain WITHOUT
// previous shot-match layers, so moving Match strength
// re-estimates from the same base grade instead of compounding.
// The result is two ordinary editable layers named as estimates.
let ccShotMatchStillId = "", ccShotMatchTimer = null;
let ccShotMatchSeq = 0;
function ccIsShotMatchLayer(layer) {
  return String(layer.name || "")
    .startsWith("Shot match (estimate)");
}
function shotMatchSummary(estimate) {
  const p = estimate.params || {};
  const pct = Math.round((estimate.strength ?? 1) * 100);
  return `Shot match estimate at ${pct}%: exposure ` +
    `x${Number(p.exposure).toFixed(2)} · temperature ` +
    `${Number(p.temperature).toFixed(2)} · tint ` +
    `${Number(p.tint).toFixed(2)} · saturation ` +
    `x${Number(p.saturation).toFixed(2)}` +
    ((estimate.warnings || []).length
      ? " — " + estimate.warnings.join("; ") : "") +
    ". Estimate from overall colour statistics; tune or " +
    "bypass the Shot match layers like any grade.";
}
async function matchToStill(still) {
  const job = ccJob();
  if (!job) {
    galleryStatus("Pick a job folder first — shot match " +
      "measures its graded frame against the still.");
    return null;
  }
  const seq = ++ccShotMatchSeq;
  const strength = Number(
    ($("cc-match-strength") || {}).value ?? 80) / 100;
  const stripMatch = (entries) => entries
    .filter((l) => !ccIsShotMatchLayer(l))
    .map((l) => l.group
      ? { ...l, children: stripMatch(l.children) } : l);
  const baseStack = stripMatch(ccSerializeStack());
  galleryStatus(`Estimating shot match to “${still.name}”…`);
  const r = await api("POST", "/api/gallery/shot-match", {
    still_id: still.id, job_dir: job, frame: ccFrame(),
    stack: baseStack, strength })
    .catch((e) => ({ error: e.message }));
  if (seq !== ccShotMatchSeq) return null;  // newer match won
  if (!r || r.error || !Array.isArray(r.layers)) {
    galleryStatus("Shot match failed: " +
      ((r && r.error) || "no reply"));
    showToast("Shot match failed: " +
      ((r && r.error) || "no reply"), "error");
    return null;
  }
  // Replace previous match layers in place (same position in
  // the chain when there were any), else append at the end.
  const firstOld = ccStack.findIndex(ccIsShotMatchLayer);
  ccStack = ccStack.filter((l) => !ccIsShotMatchLayer(l));
  const layers = r.layers.map((spec) =>
    ccNewLayer(spec.effect_id, spec.params, spec.name))
    .filter(Boolean);
  const at = firstOld >= 0
    ? Math.min(firstOld, ccStack.length) : ccStack.length;
  ccStack.splice(at, 0, ...layers);
  if (layers.length) ccSelected = layers[layers.length - 1].uid;
  ccShotMatchStillId = still.id;
  ccRenderChain(); ccRenderInspector();
  scheduleCcPreview();
  const summary = shotMatchSummary(r);
  galleryStatus(summary);
  ccStatus(summary);
  return r;
}
function queueShotMatchStrength() {
  const out = $("cc-match-strength-value");
  if (out) out.textContent =
    $("cc-match-strength").value + "%";
  if (!ccShotMatchStillId) return;
  const still = ccStills.find(
    (s) => s.id === ccShotMatchStillId);
  if (!still) return;
  clearTimeout(ccShotMatchTimer);
  ccShotMatchTimer = setTimeout(() => matchToStill(still), 350);
}
async function grabStill(source) {
  const isCc = source === "cc";
  const job = isCc ? ccJob() : ($("rel-job").value || "").trim();
  const say = isCc ? ccStatus
    : (m) => { $("rel-status").textContent = m; };
  if (!job) {
    say("Pick a job folder first — a still grabs its frame.");
    return null;
  }
  const btn = $(isCc ? "cc-grab-still" : "rel-grab-still");
  if (btn) btn.disabled = true;
  say("Grabbing still…");
  const body = isCc
    ? { action: "grab", source, job_dir: job,
        frame: ccFrame(), stack: ccSerializeStack() }
    : { action: "grab", source, job_dir: job,
        frame: relPlayer.frame, settings: sliderSettings() };
  const r = await api("POST", "/api/gallery/stills", body)
    .catch((e) => ({ error: e.message }));
  if (btn) btn.disabled = false;
  if (!r || r.error || !r.still) {
    say("Grab still failed: " + ((r && r.error) || "no reply"));
    showToast("Grab still failed: " +
      ((r && r.error) || "no reply"), "error");
    return null;
  }
  ccStills = r.stills || ccStills;
  renderGalleryStills();
  const evicted = r.still.evicted
    ? ` Library full — oldest still removed.` : "";
  say(`Still “${r.still.name}” saved to the gallery.` + evicted);
  galleryStatus(`Still “${r.still.name}” saved — Wipe vs live ` +
    "compares it against the current grade." + evicted);
  showToast(`Gallery still saved: ${r.still.name}`, "success");
  return r.still;
}
function applyCcViewPrefs(s) {
  if (!s) return;
  if (s.cc_chain_view && s.cc_chain_view !== ccChainView)
    ccSetChainView(s.cc_chain_view, false);
  const layout = $("cc-scope-layout");
  if (layout && s.cc_scope_layout)
    layout.value = s.cc_scope_layout;
  const skin = $("cc-scope-skin");
  if (skin) skin.checked = !!s.cc_scope_skin_tone;
  if (Array.isArray(s.cc_tool_favourites))
    ccToolFavourites = [...s.cc_tool_favourites];
  if (Array.isArray(s.cc_tool_recents))
    ccToolRecents = [...s.cc_tool_recents];
  if (ccRegistry.length) ccRenderTools();
  ccDrawScopes();
}

// ---- Wiring ----
function ccSyncFromRelight(from) {
  let job = "";
  if (from === "stage") job = $("stage-char").value.trim();
  if (!job) job = $("rel-job").value.trim();
  if (job) $("cc-job").value = job;
  if (typeof relPlayer !== "undefined" && relPlayer &&
      typeof relPlayer.frame === "number")
    $("cc-frame").value = relPlayer.frame;
  if (typeof refreshCcJobInfo === "function")
    refreshCcJobInfo();
  if (typeof ccTransportRender === "function")
    ccTransportRender();
  if (ccStack.length || job) scheduleCcPreview();
}
let ccHoldBeforePrev = null;
function ccHoldBefore(on) {
  const cmp = $("cc-compare");
  if (!cmp) return;
  if (on) {
    if (ccHoldBeforePrev !== null) return;
    ccHoldBeforePrev = cmp.value;
    cmp.value = "before";
  } else {
    if (ccHoldBeforePrev === null) return;
    cmp.value = ccHoldBeforePrev;
    ccHoldBeforePrev = null;
  }
  ccApplyCompare();
}
function initColorCorrection() {
  if (!$("section-color")) return;
  document.querySelectorAll(".cc-open").forEach((b) =>
    b.addEventListener("click", () =>
      ccSyncFromRelight(b.dataset.ccFrom)));
  const navBtn = document.querySelector(
    '#nav-items button[data-section="color"]');
  if (navBtn) navBtn.addEventListener("click", () => {
    if (!$("cc-job").value.trim()) ccSyncFromRelight("relight");
    else if (ccStack.length) scheduleCcPreview();
  });
  $("cc-pick").addEventListener("click", async () => {
    if (!window.amvfx || !window.amvfx.pickFolder) return;
    const picked = await window.amvfx.pickFolder();
    if (picked) {
      $("cc-job").value = picked;
      $("rel-job").value = picked;
      if (typeof ccJobChanged === "function") ccJobChanged();
      scheduleCcPreview();
    }
  });
  $("cc-job").addEventListener("change", () => {
    ccPreviewCache.clear();
    if ($("cc-job").value.trim())
      $("rel-job").value = $("cc-job").value.trim();
    if (typeof ccJobChanged === "function") ccJobChanged();
    scheduleCcPreview();
  });
  $("cc-frame").addEventListener("change", () => {
    // Frame moves go through the transport: clamp to the job,
    // sync Relight, render -- without touching undo history or
    // the draft autosave (the chain did not change).
    if (typeof ccSetFrame === "function") ccSetFrame(ccFrame());
    else { ccSyncWindowOverlay(); scheduleCcPreview(); }
  });
  initCcWindowOverlay();
  initRelightCurve();
  const lutFile = $("cc-lut-file");
  if (lutFile) lutFile.addEventListener("change", () => {
    const file = lutFile.files && lutFile.files[0];
    const targetUid = lutFile.dataset.targetUid || "";
    lutFile.value = "";
    delete lutFile.dataset.targetUid;
    ccImportLutFile(file, targetUid);
  });
  const lutImport = $("cc-lut-import");
  if (lutImport) lutImport.addEventListener("click", () => {
    if (lutFile) { delete lutFile.dataset.targetUid;
      lutFile.click(); }
  });
  const lutExport = $("cc-lut-export");
  if (lutExport) lutExport.addEventListener("click", ccExportCube);
  $("cc-preview-btn").addEventListener("click", runCcPreview);
  $("cc-compare").addEventListener("change", ccApplyCompare);
  const holdBtn = $("cc-hold-before");
  if (holdBtn) {
    holdBtn.addEventListener("pointerdown", (e) => {
      e.preventDefault(); ccHoldBefore(true); });
    for (const ev of ["pointerup", "pointerleave",
                      "pointercancel", "blur"])
      holdBtn.addEventListener(ev, () => ccHoldBefore(false));
    holdBtn.addEventListener("keydown", (e) => {
      if ((e.key === " " || e.key === "Enter") && !e.repeat) {
        e.preventDefault(); ccHoldBefore(true);
      }
    });
    holdBtn.addEventListener("keyup", (e) => {
      if (e.key === " " || e.key === "Enter")
        ccHoldBefore(false);
    });
  }
  $("cc-split").addEventListener("input", ccApplyCompare);
  $("cc-scope-mode").addEventListener("change", ccDrawScopes);
  $("cc-scope-source").addEventListener("change", ccDrawScopes);
  $("cc-scope-layout").addEventListener("change", (e) => {
    ccDrawScopes();
    if (state.settings)
      state.settings.cc_scope_layout = e.target.value;
    saveSettings({ cc_scope_layout: e.target.value })
      .catch(() => {});
  });
  $("cc-scope-skin").addEventListener("change", (e) => {
    ccDrawScopes();
    if (state.settings)
      state.settings.cc_scope_skin_tone = e.target.checked;
    saveSettings({ cc_scope_skin_tone: e.target.checked })
      .catch(() => {});
  });
  $("cc-undo").addEventListener("click", ccUndo);
  $("cc-redo").addEventListener("click", ccRedo);
  $("cc-snapshot").addEventListener("click", ccTakeSnapshot);
  $("cc-grab-still").addEventListener("click", () =>
    grabStill("cc"));
  const relGrab = $("rel-grab-still");
  if (relGrab) relGrab.addEventListener("click", () =>
    grabStill("relight"));
  $("cc-still-wipe").addEventListener("input", applyStillWipe);
  $("cc-still-clear").addEventListener("click", () =>
    setStillCompare(null));
  const matchStrength = $("cc-match-strength");
  if (matchStrength)
    matchStrength.addEventListener("input",
      queueShotMatchStrength);
  $("cc-view-cards").addEventListener("click", () =>
    ccSetChainView("cards"));
  $("cc-view-nodes").addEventListener("click", () =>
    ccSetChainView("nodes"));
  loadGalleryStills();
  $("cc-stage").addEventListener("click", (e) => {
    if (Date.now() < ($("cc-stage")._zoomSuppressClickUntil || 0))
      return;  // trailing click of a zoom pan, not a pick
    if (ccEyedropperPick(e)) e.stopPropagation();
  });
  ccRenderHistoryBar();
  $("cc-tool-search").addEventListener("input", ccRenderTools);
  $("cc-look-search").addEventListener("input", ccRenderLooks);
  $("cc-look-thumbs").addEventListener("click", ccRenderThumbs);
  const chain = $("cc-chain");
  chain.addEventListener("dragover", (e) => e.preventDefault());
  chain.addEventListener("drop", (e) => {
    e.preventDefault();
    ccHandleDrop(e, undefined);
  });
  $("cc-group").addEventListener("click", ccGroupSelected);
  $("cc-copy-grade").addEventListener("click", ccCopyGrade);
  $("cc-paste-grade").addEventListener("click", (e) =>
    ccPasteGrade(e.shiftKey));
  $("cc-bypass-all").addEventListener("click", () => {
    if (!ccStack.length) {
      ccStatus("Chain is empty — nothing to bypass.");
      return;
    }
    if (!ccStack.some((l) => !l.locked)) {
      ccStatus("Every layer is locked — unlock one first.");
      return;
    }
    const anyOn = ccStack.some((l) => l.enabled && !l.locked);
    ccStack.forEach((l) => { if (!l.locked) l.enabled = !anyOn; });
    ccRenderChain(); ccRenderInspector();
    scheduleCcPreview();
    ccStatus(anyOn ? "All unlocked layers bypassed."
                   : "All unlocked layers enabled.");
  });
  $("cc-clear").addEventListener("click", () => {
    const locked = ccStack.filter((l) => l.locked).length;
    if (ccStack.length &&
        !confirm("Clear the whole layer chain?" +
          (locked ? ` That includes ${locked} locked layer(s).`
                  : ""))) return;
    ccStack = []; ccSelected = "";
    ccRenderChain(); ccRenderInspector();
    scheduleCcPreview();
  });
  $("cc-save-stack").addEventListener("click", async () => {
    const job = ccJob();
    if (!job) { ccStatus("Pick a job folder to save into."); return; }
    const r = await api("POST", "/api/effects/stack",
      { job_dir: job, stack: ccSerializeStack() })
      .catch((e) => ({ error: e.message }));
    ccStatus(r && !r.error
      ? `Stack saved to ${r.path || "the job folder"}.`
      : "Save failed: " + ((r && r.error) || "no reply"));
    if (r && !r.error)
      showToast("Color Correction stack saved to the job folder",
        "success", { actionLabel: "Render / Export",
          onAction: () => $("cc-export").click() });
    else showToast("Stack save failed: " +
      ((r && r.error) || "no reply"), "error");
  });
  $("cc-load-stack").addEventListener("click", async () => {
    const job = ccJob();
    if (!job) { ccStatus("Pick a job folder to load from."); return; }
    const r = await api("POST", "/api/effects/stack",
      { action: "load", job_dir: job })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      ccStatus("Load failed: " + ((r && r.error) || "no reply"));
      return;
    }
    ccApplyStackEntries(r.stack, "the job's saved stack", false);
  });
  $("cc-export").addEventListener("click", async () => {
    const job = ccJob();
    if (!job) {
      ccStatus("Pick a job folder first — Render / Export grades " +
        "every frame of the job with the layer chain.");
      return;
    }
    if (!ccStack.some((l) => l.enabled && l.opacity > 0)) {
      ccStatus("Add a tool or look first — the layer chain has " +
        "no enabled layer to render.");
      return;
    }
    const mode = $("cc-export-mode").value;
    const exportBtn = $("cc-export");
    if (exportBtn.disabled) return;
    exportBtn.disabled = true;
    ccStatus(mode === "video"
      ? "Rendering colour stack to video…"
      : "Rendering colour stack to image sequence…");
    try {
      const r = await runJob("color-render", {
        job_dir: job, stack: ccSerializeStack(),
        output_mode: mode, frame_range: workAreaPayload(job),
      }, "cc-progress");
      const where = (r && (r.color_video || r.color_dir)) || job;
      const warn = ((r && r.warnings) || []).join(" · ");
      ccStatus(`Rendered ${(r && r.frames) || 0} frame(s)` +
        (r && r.frame_range ? ` (work area frames ` +
          `${r.frame_range.start + 1}-${r.frame_range.end + 1})`
          : "") + ` to ` +
        `${where} — stack saved to the job folder.` +
        (r && r.audio && mode !== "video"
          ? " Audio: " + r.audio.note + "." : "") +
        (warn ? " " + warn : ""));
    } catch (e) {
      ccStatus("Render failed: " + e.message);
    } finally {
      exportBtn.disabled = false;
    }
  });
  $("cc-preset-save").addEventListener("click", async () => {
    const name = $("cc-preset-name").value.trim();
    if (!name) { ccStatus("Name the stack preset first."); return; }
    if (!ccStack.length) {
      ccStatus("Chain is empty — add a tool or look before " +
        "saving a stack preset.");
      return;
    }
    if (Object.prototype.hasOwnProperty.call(ccPresets, name) &&
        !confirm("Replace the existing stack preset “" + name + "”?"))
      return;
    const r = await api("POST", "/api/effects/preset",
      { name, stack: ccSerializeStack() })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      ccStatus("Preset save failed: " +
        ((r && r.error) || "no reply"));
      return;
    }
    ccPresets[name] = ccSerializeStack();
    ccSelectedPreset = name;
    ccRenderLooks();
    renderPresets(); // unified browser follows stack presets
    ccStatus(`Saved stack preset “${esc(name)}”.`);
    showToast("Saved stack preset “" + name + "”", "success", {
      actionLabel: "Open Presets",
      onAction: () => goto("presets") });
  });
  $("cc-preset-delete").addEventListener("click", async () => {
    const name = $("cc-preset-name").value.trim() ||
      ccSelectedPreset;
    if (!name) { ccStatus("Pick a stack preset to delete."); return; }
    const r = await api("POST", "/api/effects/preset",
      { action: "delete", name })
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      ccStatus("Preset delete failed: " +
        ((r && r.error) || "no reply"));
      return;
    }
    delete ccPresets[name];
    delete ccPresetThumbs[name];
    if (ccSelectedPreset === name) ccSelectedPreset = "";
    ccRenderLooks();
    renderPresets();
    ccStatus(`Deleted stack preset “${esc(name)}”.`);
    showToast("Deleted stack preset “" + name + "”", "success");
  });
}
let ccRegistryLoad = null;
function loadCcRegistry() {
  // Registry + looks load once per launch (bundle 6): repeat
  // callers share the in-flight/settled promise instead of
  // refetching 60 effects on every status refresh. A failed load
  // clears the memo so the next call retries truthfully.
  if (ccRegistryLoad) return ccRegistryLoad;
  ccRegistryLoad = loadCcRegistryOnce().then((ok) => {
    if (!ok) ccRegistryLoad = null;
    return ok;
  });
  return ccRegistryLoad;
}
async function loadCcRegistryOnce() {
  const [r, looks] = await Promise.all([
    api("GET", "/api/effects").catch(() => null),
    api("GET", "/api/looks").catch(() => null),
  ]);
  if (r && !r.error) {
    ccRegistry = r.effects || [];
    ccCategories = r.categories || [];
    ccStages = r.stages || [];
    if (r.blend_modes && r.blend_modes.length)
      ccBlendModes = r.blend_modes;
    if (r.targets && r.targets.length) ccTargets = r.targets;
    ccPresets = r.presets || {};
    ccPresetCategories = r.preset_categories || {};
  }
  if (looks && looks.looks) {
    ccLooks = looks.looks;
    presetBrowserLooks = looks.looks;
  }
  ccRenderAll();
  if (typeof renderPresets === "function") renderPresets();
  if (!r || r.error) {
    ccStatus("Effects registry did not load — tools unavailable.");
    return false;
  }
  return true;
}
initColorCorrection();
loadCcRegistry();


// ---- Keyboard shortcuts + help overlay (v0.263.0) ----
// Player shortcuts (Space/arrows/Home/End/M/L/F in Generate +
// Relight) and Ctrl+Shift+D (Relight split) already exist and
// keep their keys; everything here avoids them and never fires
// while typing in a field (except Esc / tab cycling).
const SECTION_SEARCH = {
  relight: "rel-tool-search", stage: "look-search",
  color: "cc-tool-search", models: "models-filter",
  extensions: "discover-q",
};
function activeSection() {
  const el = document.querySelector(".section.active");
  return el ? el.id.replace("section-", "") : "";
}
function gotoByKeyboard(section) {
  goto(section);
  const btn = document.querySelector(
    `#nav-items button[data-section="${section}"]`);
  if (btn) btn.focus();
}
let shortcutsReturnFocus = null;
function toggleShortcutsHelp(show) {
  const overlay = $("shortcuts-overlay");
  if (!overlay) return;
  const open = show !== undefined ? show : overlay.hidden;
  if (open && overlay.hidden) {
    shortcutsReturnFocus = document.activeElement;
    overlay.hidden = false;
    const close = $("shortcuts-close");
    if (close) close.focus();
  } else if (!open && !overlay.hidden) {
    overlay.hidden = true;
    if (shortcutsReturnFocus &&
        document.contains(shortcutsReturnFocus))
      shortcutsReturnFocus.focus();
    shortcutsReturnFocus = null;
  }
}
const shortcutsBtn = $("shortcuts-open");
if (shortcutsBtn) shortcutsBtn.addEventListener("click", () =>
  toggleShortcutsHelp(true));
const shortcutsClose = $("shortcuts-close");
if (shortcutsClose) shortcutsClose.addEventListener("click", () =>
  toggleShortcutsHelp(false));
const shortcutsOverlay = $("shortcuts-overlay");
if (shortcutsOverlay) shortcutsOverlay.addEventListener("click",
  (e) => { if (e.target === shortcutsOverlay)
    toggleShortcutsHelp(false); });

document.addEventListener("keydown", (e) => {
  // The command palette is modal: section cycling / layer keys
  // must not act on the app behind it (its own handler owns
  // arrows/Enter/Esc; Ctrl+K toggles it closed).
  const palette = $("palette-overlay");
  if (palette && !palette.hidden) return;
  const tag = (e.target && e.target.tagName) || "";
  const typing = /INPUT|TEXTAREA|SELECT/.test(tag) ||
    (e.target && e.target.isContentEditable);
  // Help overlay: Esc closes from anywhere.
  if (e.key === "Escape" && shortcutsOverlay &&
      !shortcutsOverlay.hidden) {
    e.preventDefault(); toggleShortcutsHelp(false); return;
  }
  // Tab cycling works even while typing (focus lands on the nav
  // button, so the field being left is never left hidden).
  if (e.ctrlKey && e.key === "Tab") {
    e.preventDefault();
    const sections = [...document.querySelectorAll(
      "#nav-items button")].map((b) => b.dataset.section);
    const i = sections.indexOf(activeSection());
    const next = sections[(i + (e.shiftKey ? -1 : 1) +
      sections.length) % sections.length];
    gotoByKeyboard(next);
    return;
  }
  if (e.altKey && !e.ctrlKey && !e.metaKey &&
      /^[1-9]$/.test(e.key)) {
    const sections = [...document.querySelectorAll(
      "#nav-items button")].map((b) => b.dataset.section);
    const section = sections[Number(e.key) - 1];
    if (section) { e.preventDefault(); gotoByKeyboard(section); }
    return;
  }
  if (typing || (e.metaKey && !/^[zZyY]$/.test(e.key))) return;
  if (e.key === "?" && !e.ctrlKey && !e.altKey) {
    e.preventDefault(); toggleShortcutsHelp(); return;
  }
  if (e.key === "/" && !e.ctrlKey && !e.altKey) {
    const id = SECTION_SEARCH[activeSection()];
    const input = id && $(id);
    if (input) { e.preventDefault(); input.focus();
      input.select(); }
    return;
  }
  if (activeSection() === "relight" &&
      (e.ctrlKey || e.metaKey) &&
      (e.key === "z" || e.key === "Z")) {
    e.preventDefault();
    if (e.shiftKey) relRedo(); else relUndo();
    return;
  }
  if (activeSection() === "relight" &&
      (e.ctrlKey || e.metaKey) &&
      (e.key === "y" || e.key === "Y")) {
    e.preventDefault(); relRedo(); return;
  }
  if (activeSection() !== "color") return;
  if (e.key === "Escape" && ccEyedropperArmed) {
    e.preventDefault();
    ccEyedropperArmed = false;
    const stage = $("cc-stage");
    if (stage) stage.classList.remove("cc-picking");
    ccRenderInspector();
    ccStatus("Eyedropper cancelled.");
    return;
  }
  if ((e.ctrlKey || e.metaKey) &&
      (e.key === "z" || e.key === "Z")) {
    e.preventDefault();
    if (e.shiftKey) ccRedo(); else ccUndo();
    return;
  }
  if ((e.ctrlKey || e.metaKey) &&
      (e.key === "y" || e.key === "Y")) {
    e.preventDefault(); ccRedo(); return;
  }
  const layer = ccSelectedLayer();
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey &&
      (e.key === "d" || e.key === "D")) {
    if (layer) { e.preventDefault();
      ccDuplicateLayer(layer.uid); }
    return;
  }
  if ((e.ctrlKey || e.metaKey) &&
      (e.key === "s" || e.key === "S")) {
    e.preventDefault();
    $("cc-save-stack").click();
    return;
  }
  if ((e.ctrlKey || e.metaKey) &&
      (e.key === "e" || e.key === "E")) {
    e.preventDefault();
    $("cc-export").click();
    return;
  }
  if (e.ctrlKey || e.metaKey) return;
  if (e.key === "\\" && !e.repeat) {
    e.preventDefault(); ccHoldBefore(true); return;
  }
  if (!layer) return;
  if (e.altKey && (e.key === "ArrowLeft" ||
                   e.key === "ArrowRight")) {
    e.preventDefault();
    ccMoveLayer(layer.uid, e.key === "ArrowLeft" ? -1 : 1);
    ccRenderInspector();
    return;
  }
  if (e.altKey) return;
  if (e.key === "Delete" || e.key === "Backspace") {
    e.preventDefault();
    if (ccDeleteLayer(layer.uid) && ccSelected) {
      const name = document.querySelector(
        `.cc-layer[data-uid="${ccSelected}"] .cc-layer-name, ` +
        `.cc-node[data-uid="${ccSelected}"] .cc-node-name`);
      if (name) name.focus();
    }
  } else if (e.key === "b" || e.key === "B") {
    if (!e.repeat) { e.preventDefault();
      ccToggleLayer(layer.uid); }
  } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") &&
             e.target.closest &&
             e.target.closest(".cc-chain")) {
    // Plain arrows move selection only from inside the chain;
    // elsewhere they keep scrolling / slider behaviour.
    e.preventDefault();
    const idx = ccStack.findIndex((l) => l.uid === layer.uid);
    const next = ccStack[idx +
      (e.key === "ArrowLeft" ? -1 : 1)];
    if (next) {
      ccSelectLayer(next.uid);
      const name = document.querySelector(
        `.cc-layer[data-uid="${next.uid}"] .cc-layer-name, ` +
        `.cc-node[data-uid="${next.uid}"] .cc-node-name`);
      if (name) name.focus();
    }
  }
});
document.addEventListener("keyup", (e) => {
  if (e.key === "\\") ccHoldBefore(false);
});
window.addEventListener("blur", () => ccHoldBefore(false));


// ---- Stage light XYZ pad ----
function syncStageLightPad() {
  const pad = $("stage-light-pad"), dot = $("stage-light-dot");
  if (!pad || !dot) return;
  const x = Number($("stage-light-x").value);
  const z = Number($("stage-light-z").value);
  dot.style.left = ((x / 1.5) * 0.5 + 0.5) * 100 + "%";
  // Pad top is labelled "behind" (z = -1.5), bottom "front /
  // camera" (z = +1.5): the dot used the opposite mapping, so a
  // behind-character light showed at the front edge.
  dot.style.top = (0.5 + (z / 1.5) * 0.5) * 100 + "%";
  pad.setAttribute("aria-valuetext",
    `Light X ${x.toFixed(2)}, Z ${z.toFixed(2)} (` +
    (z < -0.15 ? "behind character" : z > 0.15
      ? "in front" : "side") + ")");
  for (const k of ["x", "y", "z"])
    $("stage-light-" + k + "-value").textContent =
      $("stage-light-" + k).value;
  const hint = $("stage-light-hint");
  if (hint) hint.textContent = z < -0.15
    ? "Light behind character: shadow falls toward camera, " +
      "blending into the character base and floor."
    : z > 0.15
      ? "Light in front: shadow falls away behind the character."
      : "Side light: shadow falls to the opposite side; " +
        "lower Y = longer, softer shadow.";
}
for (const k of ["x", "y", "z"]) {
  const el = $("stage-light-" + k);
  if (el) el.addEventListener("input", () => {
    $("stage-light-align").value = "";
    syncStageLightPad();
  });
}
const stageLightPad = $("stage-light-pad");
if (stageLightPad) {
  const drag = (e) => {
    const r = stageLightPad.getBoundingClientRect();
    if (!r.width || !r.height) return;  // hidden pad: no NaN XYZ
    const fx = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    const fy = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
    $("stage-light-x").value = ((fx - 0.5) * 3).toFixed(2);
    // Top edge = behind (z -1.5), bottom = front (z +1.5), as
    // labelled; this was inverted, so dragging to "behind" put
    // the light in front and the shadow fell the wrong way.
    $("stage-light-z").value = ((fy - 0.5) * 3).toFixed(2);
    $("stage-light-align").value = "";
    syncStageLightPad();
  };
  stageLightPad.addEventListener("pointerdown", (e) => {
    stageLightPad.setPointerCapture(e.pointerId); drag(e);
    const move = (ev) => drag(ev);
    const up = () => {
      stageLightPad.removeEventListener("pointermove", move);
      stageLightPad.removeEventListener("pointerup", up);
      stageLightPad.removeEventListener("pointercancel", up);
    };
    stageLightPad.addEventListener("pointermove", move);
    stageLightPad.addEventListener("pointerup", up);
    // Touch/pen cancel left the move listener armed: the next
    // hover over the pad kept dragging the light.
    stageLightPad.addEventListener("pointercancel", up);
  });
  // role="slider" must be focusable + arrow-operable (the X/Z
  // range inputs beside it remain the precise controls).
  stageLightPad.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 0.25 : 0.05;
    const xEl = $("stage-light-x"), zEl = $("stage-light-z");
    let x = Number(xEl.value), z = Number(zEl.value);
    if (e.key === "ArrowLeft") x -= step;
    else if (e.key === "ArrowRight") x += step;
    else if (e.key === "ArrowUp") z -= step;   // up = behind
    else if (e.key === "ArrowDown") z += step; // down = front
    else return;
    e.preventDefault();
    xEl.value = Math.max(-1.5, Math.min(1.5, x)).toFixed(2);
    zEl.value = Math.max(-1.5, Math.min(1.5, z)).toFixed(2);
    $("stage-light-align").value = "";
    syncStageLightPad();
  });
}
const stageLightAlign = $("stage-light-align");
if (stageLightAlign) stageLightAlign.addEventListener("change", () => {
  const presets = { three_quarter: [0.55, 1.35, 0.65],
    front: [0, 1.3, 1], behind: [0, 1.3, -1],
    left: [-1, 1.2, 0.15], right: [1, 1.2, 0.15],
    top: [0, 2, 0.25], low_front: [0.35, 0.35, 1],
    low_behind: [-0.35, 0.35, -1] };
  const p = presets[stageLightAlign.value];
  if (p) {
    $("stage-light-x").value = p[0];
    $("stage-light-y").value = p[1];
    $("stage-light-z").value = p[2];
    syncStageLightPad();
  }
});
syncStageLightPad();


// ---- Preview zoom / pan (bundle 12) ---------------------------
// Wheel zooms to the cursor, drag pans when zoomed, Fit / 100%
// buttons reset -- in Color Correction and Relight. The media
// elements transform; Relight light handles map through the same
// state (lightHandlePos / setLightFromPointer), and the CC
// eyedropper already samples through getBoundingClientRect, so
// it stays exact at any zoom. Pure helpers node-tested.
function clampZoomScale(scale) {
  const n = Number(scale);
  if (!isFinite(n) || n <= 0) return 1;
  return Math.min(8, Math.max(0.1, n));
}
function clampZoomPan(state, stageW, stageH) {
  const scale = clampZoomScale(state && state.scale);
  const maxX = scale > 1 ? stageW * (scale - 1) / 2 : 0;
  const maxY = scale > 1 ? stageH * (scale - 1) / 2 : 0;
  return { scale,
    panX: Math.min(maxX, Math.max(-maxX,
      Number(state && state.panX) || 0)),
    panY: Math.min(maxY, Math.max(-maxY,
      Number(state && state.panY) || 0)) };
}
function zoomAtPoint(state, factor, cursorX, cursorY,
                     stageW, stageH) {
  // cursorX/Y are stage pixels from the stage centre. Keep the
  // image point under the cursor fixed while scaling around it.
  const old = clampZoomPan(state, stageW, stageH);
  const scale = clampZoomScale(old.scale *
    (Number(factor) > 0 ? Number(factor) : 1));
  const ratio = scale / old.scale;
  return clampZoomPan({ scale,
    panX: cursorX - (cursorX - old.panX) * ratio,
    panY: cursorY - (cursorY - old.panY) * ratio },
    stageW, stageH);
}
function zoomFitScale(stageW, stageH, naturalW, naturalH) {
  if (!stageW || !stageH || !naturalW || !naturalH) return null;
  return Math.min(stageW / naturalW, stageH / naturalH);
}
class PreviewZoom {
  constructor(opts) {
    this.stage = $(opts.stageId);
    this.state = opts.state;
    this.mediaIds = opts.mediaIds;
    this.level = $(opts.prefix + "-zoom-level");
    this.onChange = opts.onChange || (() => {});
    this.label = opts.label || "Preview";
    if (!this.stage) return;
    const bind = (id, fn) => {
      const el = $(id);
      if (el) el.addEventListener("click", fn);
    };
    bind(opts.prefix + "-zoom-in", () => this.step(1.25));
    bind(opts.prefix + "-zoom-out", () => this.step(0.8));
    bind(opts.prefix + "-zoom-fit", () => this.fit());
    bind(opts.prefix + "-zoom-100", () => this.actualSize());
    this.stage.addEventListener("wheel", (e) => {
      // Plain wheel over the preview zooms (both studios are
      // fixed-height; the page behind must not scroll away).
      e.preventDefault();
      const rect = this.stage.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const unit = e.deltaMode === 1 ? 16
        : e.deltaMode === 2 ? rect.height : 1;
      const factor = Math.exp(-e.deltaY * unit * 0.0015);
      this.set(zoomAtPoint(this.state, factor,
        e.clientX - rect.left - rect.width / 2,
        e.clientY - rect.top - rect.height / 2,
        rect.width, rect.height));
    }, { passive: false });
    this.stage.addEventListener("dblclick", (e) => {
      if (e.target.closest("button,select,input,a")) return;
      if (this.state.scale > 1.01) this.fit();
      else {
        const rect = this.stage.getBoundingClientRect();
        this.set(zoomAtPoint(this.state, 2 / this.state.scale,
          e.clientX - rect.left - rect.width / 2,
          e.clientY - rect.top - rect.height / 2,
          rect.width, rect.height));
      }
    });
    this.bindPan();
    window.addEventListener("resize", () => this.apply());
    this.apply();
  }
  media() {
    return this.mediaIds.map((id) => $(id)).filter(Boolean);
  }
  naturalSize() {
    for (const el of this.media()) {
      const w = el.naturalWidth || el.videoWidth || 0;
      const h = el.naturalHeight || el.videoHeight || 0;
      if (w && h && !el.hidden) return { w, h };
    }
    for (const el of this.media()) {
      const w = el.naturalWidth || el.videoWidth || 0;
      const h = el.naturalHeight || el.videoHeight || 0;
      if (w && h) return { w, h };
    }
    return null;
  }
  set(next) {
    const rect = this.stage.getBoundingClientRect();
    const clamped = clampZoomPan(next,
      rect.width || 0, rect.height || 0);
    this.state.scale = clamped.scale;
    this.state.panX = clamped.panX;
    this.state.panY = clamped.panY;
    this.apply();
  }
  step(factor) {
    const rect = this.stage.getBoundingClientRect();
    this.set(zoomAtPoint(this.state, factor, 0, 0,
      rect.width || 0, rect.height || 0));
  }
  fit() { this.set({ scale: 1, panX: 0, panY: 0 }); }
  actualSize() {
    const rect = this.stage.getBoundingClientRect();
    const nat = this.naturalSize();
    const fit = nat && zoomFitScale(rect.width, rect.height,
      nat.w, nat.h);
    if (!fit) {
      showToast(this.label + ": load a preview frame first — " +
        "100% needs the frame's pixel size", "info");
      return;
    }
    this.set({ scale: clampZoomScale(1 / fit),
      panX: 0, panY: 0 });
  }
  apply() {
    if (!this.stage) return;
    const rect = this.stage.getBoundingClientRect();
    if (rect.width && rect.height) {
      const clamped = clampZoomPan(this.state,
        rect.width, rect.height);
      this.state.scale = clamped.scale;
      this.state.panX = clamped.panX;
      this.state.panY = clamped.panY;
    }
    const { scale, panX, panY } = this.state;
    for (const el of this.media()) {
      el.style.transformOrigin = "center center";
      el.style.transform = scale === 1 && !panX && !panY
        ? "" : `translate(${panX}px, ${panY}px) scale(${scale})`;
    }
    this.stage.classList.toggle("preview-zoomed", scale > 1.01);
    if (this.level) {
      const nat = this.naturalSize();
      const fit = nat && rect.width
        ? zoomFitScale(rect.width, rect.height, nat.w, nat.h)
        : null;
      this.level.textContent = scale === 1 ? "Fit"
        : Math.round(scale * (fit || 1) * 100) + "%";
      this.level.title = scale === 1
        ? "Whole frame fitted — wheel to zoom, drag to pan"
        : "Zoomed — drag to pan, Fit resets, 100% is " +
          "one image pixel per screen pixel";
    }
    this.onChange();
  }
  bindPan() {
    let drag = null;
    this.stage.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || this.state.scale <= 1.01) return;
      if (e.target.closest(
        "button,select,input,a,.light-handle")) return;
      if (typeof ccEyedropperArmed !== "undefined" &&
          ccEyedropperArmed && this.stage.id === "cc-stage")
        return;  // the click is a colour pick, not a pan
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY,
        panX: this.state.panX, panY: this.state.panY,
        moved: false };
    });
    this.stage.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 4) return;
      if (!drag.moved) {
        drag.moved = true;
        try { this.stage.setPointerCapture(drag.id); }
        catch (err) { /* capture is best-effort */ }
        this.stage.classList.add("preview-panning");
      }
      const rect = this.stage.getBoundingClientRect();
      this.set(clampZoomPan({ scale: this.state.scale,
        panX: drag.panX + dx, panY: drag.panY + dy },
        rect.width, rect.height));
    });
    const end = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const moved = drag.moved;
      drag = null;
      this.stage.classList.remove("preview-panning");
      if (moved) {
        // The drag's trailing click must not toggle playback
        // (Relight video) or sample a colour (CC eyedropper).
        // Timestamp too: a click landing on the stage element
        // itself fires same-node listeners in registration
        // order, ahead of the capture swallow below.
        this.stage._zoomSuppressClickUntil = Date.now() + 350;
        const swallow = (ev) => {
          ev.preventDefault(); ev.stopPropagation();
        };
        this.stage.addEventListener("click", swallow,
          { capture: true, once: true });
        setTimeout(() => this.stage.removeEventListener(
          "click", swallow, { capture: true }), 350);
      }
    };
    this.stage.addEventListener("pointerup", end);
    this.stage.addEventListener("pointercancel", end);
  }
}
const relZoomCtl = new PreviewZoom({
  stageId: "rel-stage", prefix: "rel", state: relPreviewZoom,
  mediaIds: ["rel-video", "rel-frame", "rel-overlay",
    "rel-reference-overlay", "rel-guides-overlay"],
  label: "Relight preview",
  onChange: () => { if (typeof syncLightHandle === "function")
    syncLightHandle(); },
});
const ccZoomCtl = new PreviewZoom({
  stageId: "cc-stage", prefix: "cc", state: ccPreviewZoom,
  mediaIds: ["cc-after", "cc-before", "cc-grade-b",
    "cc-still-overlay", "cc-guides-overlay"],
  label: "Color Correction preview",
  onChange: () => { if (typeof ccSyncWindowOverlay === "function")
    ccSyncWindowOverlay(); },
});
function resetPreviewZoom(which) {
  if (which === "rel") relZoomCtl.fit();
  else if (which === "cc") ccZoomCtl.fit();
}


// ---- Command palette (bundle 12) ------------------------------
// Ctrl+K (Cmd+K on macOS): jump to any tab, tool, effect, preset
// or action with fuzzy search and full keyboard navigation. The
// index is rebuilt on every open from live state (nav, CC effect
// registry, relight/stage tool registries, preset browser
// entries), so custom presets/looks appear as soon as they exist
// and nothing stale is offered. Pure ranking helpers node-tested.
function fuzzyMatchPositions(query, text) {
  const q = String(query || "").toLowerCase();
  const t = String(text || "").toLowerCase();
  if (!q) return [];
  const at = t.indexOf(q);
  if (at >= 0)
    return Array.from({ length: q.length }, (_, i) => at + i);
  const positions = [];
  let ti = 0;
  for (const ch of q) {
    const found = t.indexOf(ch, ti);
    if (found < 0) return null;
    positions.push(found);
    ti = found + 1;
  }
  return positions;
}
function fuzzyScore(query, text) {
  const q = String(query || "").trim().toLowerCase();
  const t = String(text || "").toLowerCase();
  if (!q) return 0;
  if (t === q) return 1000;
  if (t.startsWith(q)) return 900 - t.length;
  const wordAt = t.split(/[^a-z0-9]+/)
    .findIndex((w) => w.startsWith(q));
  if (wordAt >= 0) return 800 - wordAt * 10 - t.length;
  const at = t.indexOf(q);
  if (at >= 0) return 700 - at * 2 - t.length;
  const positions = fuzzyMatchPositions(q, t);
  if (!positions) return null;
  const span = positions[positions.length - 1] - positions[0] + 1;
  return 500 - (span - q.length) * 8 - positions[0] * 2 -
    t.length;
}
function paletteRank(entries, query, cap) {
  const q = String(query || "").trim();
  const limit = cap || 40;
  if (!q) return { total: entries.length,
    shown: entries.slice(0, limit) };
  const scored = [];
  for (const entry of entries) {
    // Every query token must match somewhere (label first, then
    // hint/keywords); the label score dominates the ranking.
    let total = 0, ok = true;
    for (const token of q.toLowerCase().split(/\s+/)) {
      const labelScore = fuzzyScore(token, entry.label);
      const restScore = fuzzyScore(token,
        (entry.hint || "") + " " + (entry.keywords || ""));
      const best = labelScore === null ? restScore
        : restScore === null ? labelScore
        : Math.max(labelScore, restScore - 150);
      if (best === null) { ok = false; break; }
      total += best;
    }
    if (ok) scored.push({ entry, score: total });
  }
  scored.sort((a, b) => b.score - a.score ||
    a.entry.label.length - b.entry.label.length ||
    a.entry.label.localeCompare(b.entry.label));
  return { total: scored.length,
    shown: scored.slice(0, limit).map((s) => s.entry) };
}
function paletteTitleCase(text) {
  return String(text || "").replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
function paletteFocusControl(section, controlId) {
  goto(section);
  const el = $(controlId);
  if (!el) return;
  // Clear a search that is hiding the target, open its group,
  // select its Relight tab -- landing on a hidden control is a
  // dead end dressed as a jump.
  if (section === "relight") {
    const search = $("rel-tool-search");
    if (search && search.value) {
      search.value = "";
      if (typeof applyToolSearch === "function")
        applyToolSearch();
    }
    const tagged = el.closest("[data-rel-stage]");
    if (tagged && typeof selectRelightStage === "function")
      selectRelightStage(tagged.dataset.relStage);
  }
  if (section === "stage") {
    const search = $("stage-tool-search");
    if (search && search.value) {
      search.value = "";
      if (typeof applyStageToolSearch === "function")
        applyStageToolSearch();
    }
  }
  let node = el.parentElement;
  while (node) {
    if (node.tagName === "DETAILS") node.open = true;
    node = node.parentElement;
  }
  const label = el.closest("label") || el;
  label.hidden = false;
  if (label.scrollIntoView)
    label.scrollIntoView({ block: "center" });
  el.focus({ preventScroll: true });
  label.classList.remove("palette-flash");
  void label.offsetWidth;  // restart the flash animation
  label.classList.add("palette-flash");
  setTimeout(() => label.classList.remove("palette-flash"), 1600);
}
function paletteClick(section, buttonId, label) {
  goto(section);
  const btn = $(buttonId);
  if (!btn) return;
  if (btn.disabled) {
    showToast(label + " is unavailable right now — " +
      "it is disabled in " +
      (section === "color" ? "Color Correction" : section),
      "warning", { actionLabel: "View",
        onAction: () => goto(section) });
    return;
  }
  btn.click();
}
function buildPaletteEntries() {
  const entries = [];
  document.querySelectorAll("#nav-items button").forEach((b) => {
    const label = b.textContent.replace(/\s+/g, " ").trim()
      .replace(/^[^\w]+/, "");
    entries.push({ kind: "Tab", label,
      hint: "Go to section", keywords: b.dataset.section,
      run: () => gotoByKeyboard(b.dataset.section) });
  });
  const actions = [
    ["Generate passes", "Run the pass generator", "generate",
      "gen-run"],
    ["Add clip to batch queue",
      "Queue clip with its current settings", "generate",
      "gen-queue-add"],
    ["Run batch queue", "Generate queued clips in order",
      "generate", "gen-queue-run"],
    ["Render relit clip", "Render the Relight look", "relight",
      "rel-render"],
    ["Queue relight render", "Render queue on Home", "relight",
      "rel-queue-render"],
    ["Queue Color Correction render", "Render queue on Home",
      "color", "cc-queue-render"],
    ["Queue timeline render", "Render queue on Home", "relight",
      "rel-tl-queue-render"],
    ["Save project (.amvfxproj)", "Whole workspace to one file",
      "home", "project-save"],
    ["Open project (.amvfxproj)", "Restore a saved workspace",
      "home", "project-open"],
    ["Play / pause Color Correction preview",
      "Transport under the graded preview (Space)", "color",
      "cc-play"],
    ["Sync frame with Relight",
      "Relight and Color Correction share a playhead", "color",
      "cc-sync-relight"],
    ["Match frame to reference image",
      "Drop or pick a reference in the CC gallery", "color",
      "cc-reference-drop"],
    ["Save relight preset", "Save sliders as a custom preset",
      "relight", "rel-save-custom"],
    ["Preview Color Correction chain", "Render the layer chain",
      "color", "cc-preview-btn"],
    ["Render / Export Color Correction", "Grade every frame",
      "color", "cc-export"],
    ["Save stack to job folder", "Color Correction chain",
      "color", "cc-save-stack"],
    ["Load stack from job folder", "Color Correction chain",
      "color", "cc-load-stack"],
    ["Snapshot Color Correction chain", "Freeze to compare",
      "color", "cc-snapshot"],
    ["Grab gallery still (Color Correction)",
      "Save graded frame to stills library", "color",
      "cc-grab-still"],
    ["Grab gallery still (Relight)",
      "Save relit frame to stills library", "relight",
      "rel-grab-still"],
    ["Node graph chain view", "Layers as nodes, drag to reorder",
      "color", "cc-view-nodes"],
    ["Card chain view", "Layers as cards", "color",
      "cc-view-cards"],
    ["Undo chain edit", "Color Correction", "color", "cc-undo"],
    ["Redo chain edit", "Color Correction", "color", "cc-redo"],
    ["Bypass all layers", "Color Correction", "color",
      "cc-bypass-all"],
    ["Group selected layer", "Folder node in the chain",
      "color", "cc-group"],
    ["Copy grade", "Copy chain to paste on another job",
      "color", "cc-copy-grade"],
    ["Paste grade", "Paste copied grade (append)",
      "color", "cc-paste-grade"],
    ["Add timeline marker", "Marker at the playhead",
      "relight", "rel-tl-marker-add"],
    ["Add character to Stage", "Multi-character staging",
      "stage", "stage-add-character"],
    ["Composite Stage preview", "Character on plate", "stage",
      "stage-run"],
    ["Save Stage composite", "Write the composite file",
      "stage", "stage-save"],
    ["Install Lite models", "CPU alpha + depth", "models",
      "models-install-lite"],
    ["Install GPU models", "GPU profile + deps", "models",
      "models-install-gpu"],
    ["Check for updates", "Updates", "updates", "update-check"],
    ["Sync host extensions", "AE / Blender / Resolve copies",
      "updates", "sync-extensions"],
    ["Save customization", "Theme, accent, motion", "settings",
      "set-save"],
    ["Export settings + presets", "One JSON file", "settings",
      "set-export"],
    ["Import preset file", "Presets", "presets",
      "preset-import"],
    ["Replay guided tour", "Generate to Stage walkthrough",
      "settings", "tour-replay"],
    ["Reset workspace layout", "Panels and start section",
      "settings", "workspace-reset"],
    ["Focus preview (Relight)",
      "Hide Looks, Tools and timeline — Esc exits", "relight",
      "rel-focus-preview"],
    ["Focus preview (Color Correction)",
      "Hide Looks, Tools and chain — Esc exits", "color",
      "cc-focus-preview"],
    ["Set reference frame (Relight)",
      "Freeze current frame, wipe vs live", "relight",
      "rel-reference-set"],
    ["Reference image (Relight)",
      "Pick an image as comparison reference", "relight",
      "rel-reference-pick"],
    ["Undo lighting edit", "Relight", "relight", "rel-undo"],
    ["Redo lighting edit", "Relight", "relight", "rel-redo"],
    ["Snapshot Relight rig", "Freeze to compare / restore",
      "relight", "rel-snapshot"],
    ["History (Color Correction)",
      "Every chain edit as a clickable step", "color",
      "cc-history-summary"],
    ["History (Relight)",
      "Every lighting edit as a clickable step", "relight",
      "rel-history-summary"],
    ["Export preset: YouTube",
      "Generate output — MP4 H.264 fitted inside 3840x2160",
      "generate", "gen-export-youtube"],
    ["Export preset: TikTok",
      "Generate output — MP4 H.264 fitted inside 1080x1920",
      "generate", "gen-export-tiktok"],
    ["Export preset: Archive",
      "Generate output — 16-bit TIFF + EXR companion",
      "generate", "gen-export-archive"],
    ["Export preset: YouTube (Relight)",
      "Relight output — MP4 H.264 fitted inside 3840x2160",
      "relight", "rel-export-youtube"],
    ["Export preset: TikTok (Relight)",
      "Relight output — MP4 H.264 fitted inside 1080x1920",
      "relight", "rel-export-tiktok"],
    ["Export preset: Archive (Relight)",
      "Relight output — 16-bit TIFF + EXR companion",
      "relight", "rel-export-archive"],
  ];
  for (const [label, hint, section, buttonId] of actions)
    entries.push({ kind: "Action", label, hint,
      keywords: section + " " + buttonId,
      run: () => paletteClick(section, buttonId, label) });
  entries.push({ kind: "Action", label: "Keyboard shortcuts",
    hint: "Show every shortcut", keywords: "help keys",
    run: () => toggleShortcutsHelp(true) });
  entries.push({ kind: "Action", label: "Volumetric light cone",
    hint: "Relight — visible cone from every enabled light",
    keywords: "relight volumetric cone god rays light linking",
    run: () => paletteFocusControl("relight", "rel-cone") });
  entries.push({ kind: "Action", label: "Light linking",
    hint: "Relight light editor — subject / background / both",
    keywords: "relight light linking subject background alpha",
    run: () => paletteFocusControl("relight", "rel-le-link") });
  entries.push({ kind: "Action", label: "Gamut warning scope",
    hint: "Color Correction — saturated pixels on the sRGB rail",
    keywords: "color correction gamut warning scope hdr soft clip",
    run: () => {
      goto("color");
      const mode = $("cc-scope-mode");
      const layout = $("cc-scope-layout");
      if (layout) layout.value = "single";
      if (mode) mode.value = "gamut";
      ccDrawScopes();
    } });
  entries.push({ kind: "Action",
    label: "HDR / wide gamut notes",
    hint: "Color Correction — decode, soft clip, gamut truth",
    keywords: "hdr wide gamut pq hlg rec2020 p3 soft clip",
    run: () => {
      goto("color");
      const notes = $("cc-hdr-notes");
      if (notes) { notes.open = true;
        notes.scrollIntoView({ block: "nearest" }); }
    } });
  entries.push({ kind: "Action",
    label: "Preview guides (safe margins / thirds)",
    hint: "Relight + Color Correction preview overlay",
    keywords: "guides safe margins title action thirds centre " +
      "grid overlay composition",
    run: () => {
      const active = document.querySelector(".section.active");
      const inStudio = active &&
        (active.id === "section-relight" ||
         active.id === "section-color");
      if (!inStudio) goto("relight");
      const select = $(active && active.id === "section-color"
        ? "cc-guides" : "rel-guides");
      if (select) select.focus();
    } });
  entries.push({ kind: "Action",
    label: "Preview quality: Proxy / Balanced / Full",
    hint: "Cycle live preview resolution (renders stay full)",
    keywords: "proxy preview quality resolution balanced full " +
      "fast slow 480 960",
    run: () => cyclePreviewQuality() });
  entries.push({ kind: "Action",
    label: "Set work-area in point (I)",
    hint: "Render only in-to-out frames (Relight / CC)",
    keywords: "work area render region in out range trim",
    run: () => setWorkAreaAtPlayhead("in") });
  entries.push({ kind: "Action",
    label: "Set work-area out point (O)",
    hint: "Render only in-to-out frames (Relight / CC)",
    keywords: "work area render region in out range trim",
    run: () => setWorkAreaAtPlayhead("out") });
  entries.push({ kind: "Action",
    label: "Clear render work area",
    hint: "Renders cover the whole job again",
    keywords: "work area render region clear range",
    run: () => clearWorkArea() });
  entries.push({ kind: "Action",
    label: "Split two grades (A vs snapshot B)",
    hint: "Latest snapshot on the right, live chain left",
    keywords: "split screen two grades compare snapshot ab",
    run: () => {
      goto("color");
      const snap = ccSnapshots[ccSnapshots.length - 1];
      if (snap) ccSetGradeB(snap);
      else ccStatus("Take a Snapshot first — Split two " +
        "grades puts that snapshot (B) against the live " +
        "chain (A).");
    } });
  entries.push({ kind: "Action",
    label: "Light orbit pad (gizmo)",
    hint: "Relight — drag lights around the character in 3D",
    keywords: "relight light gizmo orbit pad azimuth elevation",
    run: () => {
      goto("relight");
      relLightEditorTab = "position";
      selectLight(relightSelectedLight, true);
      const pad = $("rel-light-gizmo");
      if (pad) { pad.scrollIntoView({ block: "center" });
        pad.focus({ preventScroll: true }); }
    } });
  for (const entry of (typeof recentProjectsNow === "function"
      ? recentProjectsNow() : []))
    entries.push({ kind: "Project",
      label: "Open recent project: " + entry.name,
      hint: "Saved " + (entry.saved_at || "recently") +
        " — queued renders restore paused",
      keywords: "recent project open workspace " + entry.name,
      run: () => openRecentProject(entry) });
  for (const desc of (typeof ccRegistry !== "undefined"
      ? ccRegistry : []))
    entries.push({ kind: "Effect",
      label: desc.label || desc.id,
      hint: "Add layer · " + (desc.category || "Color Correction") +
        (desc.stage ? " · " + desc.stage : ""),
      keywords: desc.id + " color correction effect tool",
      run: () => {
        goto("color");
        if (typeof ccSyncFromRelight === "function")
          ccSyncFromRelight("palette");
        ccAddLayer(desc.id);
        showToast("Added effect layer “" +
          (desc.label || desc.id) + "”", "success");
      } });
  for (const tool of (typeof RELIGHT_EXTRA_TOOLS !== "undefined"
      ? RELIGHT_EXTRA_TOOLS : []))
    entries.push({ kind: "Tool",
      label: paletteTitleCase(tool.label),
      hint: "Relight tool — jump to its slider",
      keywords: tool.key + " relight",
      run: () => paletteFocusControl("relight",
        "rel-x-" + tool.key) });
  for (const tool of (typeof STAGE_TOOLS !== "undefined"
      ? STAGE_TOOLS : []))
    entries.push({ kind: "Tool",
      label: paletteTitleCase(tool.label),
      hint: "Stage tool — jump to its slider",
      keywords: tool.key + " stage composite",
      run: () => paletteFocusControl("stage",
        "stage-x-" + tool.key) });
  for (const entry of (typeof presetEntriesNow === "function"
      ? presetEntriesNow() : [])) {
    const run = () => {
      if (entry.kind === "relight" ||
          entry.kind === "custom-preset") {
        goto("relight");
        applyLookPreset(entry.id);
      } else if (entry.kind === "look" ||
                 entry.kind === "custom-look") {
        openCcBrowserFor(entry.name,
          entry.kind === "custom-look"
            ? "Custom looks" : "AMV Looks");
      } else {
        goto("color");
        if (typeof ccSyncFromRelight === "function")
          ccSyncFromRelight("palette");
        if (typeof ccPresets !== "undefined" &&
            ccPresets[entry.name]) {
          ccSelectedPreset = entry.name;
          const nameBox = $("cc-preset-name");
          if (nameBox) nameBox.value = entry.name;
          ccApplyStackEntries(ccPresets[entry.name],
            `preset “${entry.name}”`, false);
          showToast("Applied stack preset “" + entry.name + "”",
            "success");
        } else {
          showToast("Stack preset “" + entry.name +
            "” is not loaded yet", "warning");
        }
      }
    };
    entries.push({ kind: entry.kindLabel.replace(/s$/, ""),
      label: entry.name,
      hint: entry.kindLabel + " · " + entry.category +
        (entry.kind === "relight" ||
         entry.kind === "custom-preset"
          ? " — apply in Relight (live preview)"
          : entry.kind === "stack"
            ? " — apply in Color Correction"
            : " — open in Color Correction"),
      keywords: (entry.description || "") + " " + entry.meta,
      run });
  }
  return entries;
}
let paletteEntries = [];
let paletteShown = [];
let paletteActive = 0;
let paletteReturnFocus = null;
function paletteHighlight(label, query) {
  const token = String(query || "").trim().split(/\s+/)[0] || "";
  const positions = token
    ? fuzzyMatchPositions(token, label) : null;
  if (!positions || !positions.length) return esc(label);
  const marked = new Set(positions);
  return [...label].map((ch, i) => marked.has(i)
    ? "<mark>" + esc(ch) + "</mark>" : esc(ch)).join("");
}
function renderPalette() {
  const input = $("palette-input"), list = $("palette-list");
  if (!input || !list) return;
  const { total, shown } = paletteRank(paletteEntries,
    input.value, 40);
  paletteShown = shown;
  paletteActive = Math.min(paletteActive,
    Math.max(0, shown.length - 1));
  const count = $("palette-count");
  if (count) count.textContent = !input.value.trim()
    ? `${paletteEntries.length} commands — tabs and actions ` +
      "first; type to search tools, effects and presets"
    : total
      ? `${total} match${total === 1 ? "" : "es"}` +
        (total > shown.length
          ? ` — showing first ${shown.length}, keep typing`
          : "")
      : "No matches — try fewer letters, e.g. “rel” or “grain”";
  list.innerHTML = shown.length ? shown.map((entry, index) =>
    `<div class="palette-item${index === paletteActive
      ? " active" : ""}" role="option" ` +
    `id="palette-item-${index}" ` +
    `aria-selected="${index === paletteActive}" ` +
    `data-index="${index}">` +
    `<span class="palette-kind">${esc(entry.kind)}</span>` +
    `<span class="palette-label">` +
    `${paletteHighlight(entry.label, input.value)}</span>` +
    `<span class="palette-hint">${esc(entry.hint || "")}</span>` +
    `</div>`).join("")
    : `<div class="palette-empty">Nothing matches “` +
      `${esc(input.value.trim())}”.</div>`;
  input.setAttribute("aria-activedescendant",
    shown.length ? "palette-item-" + paletteActive : "");
  list.querySelectorAll(".palette-item").forEach((el) => {
    el.addEventListener("click", () =>
      runPaletteEntry(Number(el.dataset.index)));
    el.addEventListener("mousemove", () => {
      const i = Number(el.dataset.index);
      if (i !== paletteActive) {
        paletteActive = i;
        renderPalette();
      }
    });
  });
  const active = list.querySelector(".palette-item.active");
  if (active && active.scrollIntoView)
    active.scrollIntoView({ block: "nearest" });
}
function openPalette() {
  const overlay = $("palette-overlay");
  if (!overlay || !overlay.hidden) return;
  if (typeof toggleShortcutsHelp === "function")
    toggleShortcutsHelp(false);
  paletteReturnFocus = document.activeElement;
  paletteEntries = buildPaletteEntries();
  paletteActive = 0;
  overlay.hidden = false;
  const input = $("palette-input");
  input.value = "";
  renderPalette();
  input.focus();
  input.select();
}
function closePalette(restoreFocus) {
  const overlay = $("palette-overlay");
  if (!overlay || overlay.hidden) return;
  overlay.hidden = true;
  if (restoreFocus !== false && paletteReturnFocus &&
      document.contains(paletteReturnFocus))
    paletteReturnFocus.focus();
  paletteReturnFocus = null;
}
function runPaletteEntry(index) {
  const entry = paletteShown[index];
  if (!entry) return;
  closePalette(false);
  entry.run();
}
const paletteOpenBtn = $("palette-open");
if (paletteOpenBtn)
  paletteOpenBtn.addEventListener("click", openPalette);
const paletteOverlayEl = $("palette-overlay");
if (paletteOverlayEl)
  paletteOverlayEl.addEventListener("click", (e) => {
    if (e.target === paletteOverlayEl) closePalette();
  });
const paletteInputEl = $("palette-input");
if (paletteInputEl) {
  paletteInputEl.addEventListener("input", () => {
    paletteActive = 0;
    renderPalette();
  });
  paletteInputEl.addEventListener("keydown", (e) => {
    const move = (delta) => {
      e.preventDefault();
      if (!paletteShown.length) return;
      paletteActive = (paletteActive + delta +
        paletteShown.length) % paletteShown.length;
      renderPalette();
    };
    if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else if (e.key === "PageDown") move(10);
    else if (e.key === "PageUp") move(-10);
    else if (e.key === "Home") {
      e.preventDefault(); paletteActive = 0; renderPalette();
    } else if (e.key === "End") {
      e.preventDefault();
      paletteActive = Math.max(0, paletteShown.length - 1);
      renderPalette();
    } else if (e.key === "Enter") {
      e.preventDefault(); runPaletteEntry(paletteActive);
    } else if (e.key === "Escape") {
      e.preventDefault(); closePalette();
    } else if (e.key === "Tab") {
      e.preventDefault();  // modal: focus stays in the search
    }
  });
}
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey &&
      (e.key === "k" || e.key === "K")) {
    e.preventDefault();
    const overlay = $("palette-overlay");
    if (overlay && !overlay.hidden) closePalette();
    else openPalette();
  }
});


// ---- Render queue + project file + reference match (bundle 19) --
// Queue: Relight / CC / timeline renders snapshot their payload
// and run sequentially in the engine (POST /api/render-queue/*),
// with progress, cancel, reorder, pause and persisted history on
// Home. Project: the whole workspace as one .amvfxproj JSON,
// validated by the engine on save and open alike. Reference:
// drop an image on the CC gallery to match the frame to it.
let rqSnapshot = null, rqSignature = "", rqPollTimer = null;
function rqStatus(msg) {
  const el = $("rq-status");
  if (el) el.textContent = msg;
}
function rqJobBase(path) {
  const parts = String(path || "").split(/[\\/]+/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : "";
}
async function enqueueRender(kind, payload, label, say) {
  const r = await api("POST", "/api/render-queue/add",
    { kind, payload, label }).catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.item) {
    const msg = "Queue failed: " + ((r && r.error) || "no reply");
    if (say) say(msg);
    showToast(msg, "error");
    return null;
  }
  rqApplySnapshot(r);
  const where = r.paused ? "queue is paused — Resume on Home"
    : (r.items || []).filter((i) => i.status === "queued")
        .length > 1 ? "waiting its turn"
    : "starting now";
  const msg = `Queued “${r.item.label}” (${where}). ` +
    "Progress, cancel and history are in the Render queue " +
    "panel on Home.";
  if (say) say(msg);
  showToast(`Queued render: ${r.item.label}`, "success",
    { actionLabel: "View queue", onAction: () => goto("home") });
  return r.item;
}
function queueRelightRender() {
  const say = (m) => { $("rel-status").textContent = m; };
  const job = $("rel-job").value.trim();
  if (!job) {
    say("Error: pick a generated AMVFX job folder first — " +
      "queueing a relight needs its passes.");
    return;
  }
  if (!isWholeCrf($("rel-crf").value)) {
    say("Error: Quality (CRF) must be a whole number 0-51 " +
      "before queueing.");
    return;
  }
  let options;
  try { options = collectOutputOptions("rel"); }
  catch (e) { say("Error: " + e.message); return; }
  const body = { job_dir: job,
    output_mode: $("rel-output-mode").value,
    image_format: $("rel-imgfmt").value,
    video_container: $("rel-container").value,
    video_codec: $("rel-codec").value,
    video_crf: Number($("rel-crf").value),
    output_options: options,
    also_exr: $("rel-also-exr").checked,
    frame_range: workAreaPayload(job),
    settings: sliderSettings() };
  // A filled custom-name field is NOT saved by a queued render:
  // saving a preset as a side effect of a background job would
  // surprise; Render / Save preset stay the explicit routes.
  enqueueRender("relight", body,
    `Relight — ${rqJobBase(job)} (${body.output_mode})`, say);
}
function queueCcRender() {
  const job = ccJob();
  if (!job) {
    ccStatus("Pick a job folder first — queueing grades every " +
      "frame of the job with the layer chain.");
    return;
  }
  if (!ccStack.some((l) => l.enabled && l.opacity > 0)) {
    ccStatus("Add a tool or look first — the layer chain has " +
      "no enabled layer to queue.");
    return;
  }
  const mode = $("cc-export-mode").value;
  enqueueRender("color-render",
    { job_dir: job, stack: ccSerializeStack(),
      output_mode: mode, frame_range: workAreaPayload(job) },
    `Color Correction — ${rqJobBase(job)} (${mode})`, ccStatus);
}
function queueTimelineRender() {
  if (!relTimeline) {
    timelineStatus("Load a job first — there is no timeline " +
      "to queue yet.");
    return;
  }
  syncTimelineFromStudio();
  const job = $("rel-job").value.trim() ||
    relTimeline.job_dir || "";
  const timeline = JSON.parse(JSON.stringify(relTimeline));
  enqueueRender("timeline-render",
    { timeline, job_dir: job, frame_range: workAreaPayload(job) },
    `Timeline — ${timeline.name || rqJobBase(job) || "timeline"}`,
    timelineStatus);
}
function rqResultText(item) {
  const r = item.result || {};
  const where = r.relit_video || r.color_video || r.relit_dir ||
    r.color_dir || r.out_dir || "";
  let text = item.stage || item.status;
  if (item.status === "done" && r.frames != null)
    text = `${r.frames} frame(s)` +
      (r.frame_range ? ` (work area ${r.frame_range.start + 1}` +
        `-${r.frame_range.end + 1})` : "") +
      (where ? ` → ${where}` : "");
  if (r.audio && r.audio.note) text += ` · audio: ${r.audio.note}`;
  if ((r.warnings || []).length)
    text += ` · ⚠ ${r.warnings.join("; ")}`;
  if (item.error && item.status !== "done")
    text += ` · ${item.error}`;
  return text;
}
function rqRow(item, finished) {
  const row = document.createElement("div");
  row.className = "rq-row rq-" + item.status;
  row.setAttribute("role", "listitem");
  row.dataset.rqId = item.id;
  const head = document.createElement("div");
  head.className = "rq-row-head";
  const title = document.createElement("b");
  title.className = "rq-label";
  title.textContent = item.label || item.kind;
  const badge = document.createElement("span");
  badge.className = "pill rq-badge";
  badge.textContent = item.cancel_requested &&
    item.status === "running" ? "cancelling" : item.status;
  head.append(title, badge);
  const bar = document.createElement("div");
  bar.className = "rq-bar";
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-label", `Progress: ${item.label}`);
  bar.setAttribute("aria-valuemin", "0");
  bar.setAttribute("aria-valuemax", "100");
  bar.setAttribute("aria-valuenow",
    String(Math.round(item.percent || 0)));
  const fill = document.createElement("div");
  fill.className = "rq-fill";
  fill.style.width = Math.min(100,
    Math.max(0, item.percent || 0)) + "%";
  bar.appendChild(fill);
  const meta = document.createElement("p");
  meta.className = "hint rq-meta";
  meta.textContent = `${Math.round(item.percent || 0)}% · ` +
    rqResultText(item) +
    (item.job_dir ? ` · ${item.job_dir}` : "");
  row.append(head, bar, meta);
  if (!finished) {
    const actions = document.createElement("div");
    actions.className = "row rq-actions";
    const mk = (label, fn, aria) => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label;
      b.dataset.focusKey = "rq:" + item.id + ":" + label;
      b.setAttribute("aria-label", aria);
      b.addEventListener("click", fn);
      actions.appendChild(b);
      return b;
    };
    if (item.status === "queued") {
      mk("↑", () => rqMove(item.id, -1),
        `Move ${item.label} earlier in the queue`);
      mk("↓", () => rqMove(item.id, 1),
        `Move ${item.label} later in the queue`);
    }
    const cancel = mk("Cancel", () => rqCancel(item.id),
      `Cancel ${item.label}`);
    if (item.cancel_requested) {
      cancel.disabled = true;
      cancel.textContent = "Cancelling…";
    }
    row.appendChild(actions);
  }
  return row;
}
function rqApplySnapshot(snapshot) {
  if (!snapshot || snapshot.error) return;
  rqSnapshot = snapshot;
  const signature = JSON.stringify([
    snapshot.items, snapshot.history, snapshot.paused]);
  if (signature === rqSignature) return;
  rqSignature = signature;
  const itemsHost = $("rq-items"), historyHost = $("rq-history");
  if (!itemsHost || !historyHost) return;
  const panel = $("render-queue-panel");
  const focusKey = captureFocusKey(panel);
  itemsHost.innerHTML = "";
  if (!(snapshot.items || []).length)
    itemsHost.innerHTML = "<p class='hint'>Queue is empty — " +
      "Queue render beside Relight / Color Correction / " +
      "timeline Render adds one.</p>";
  for (const item of snapshot.items || [])
    itemsHost.appendChild(rqRow(item, false));
  historyHost.innerHTML = "";
  if (!(snapshot.history || []).length)
    historyHost.innerHTML = "<p class='hint'>No finished " +
      "renders yet — history persists across restarts.</p>";
  for (const item of snapshot.history || [])
    historyHost.appendChild(rqRow(item, true));
  const queued = snapshot.queued_count || 0;
  $("rq-count").textContent = snapshot.running
    ? `rendering · ${queued} queued`
    : queued ? `${queued} queued` : "";
  const pauseBtn = $("rq-pause");
  if (pauseBtn) {
    pauseBtn.textContent = snapshot.paused
      ? "Resume queue" : "Pause queue";
    pauseBtn.setAttribute("aria-pressed",
      String(!!snapshot.paused));
  }
  if (snapshot.warning) rqStatus(snapshot.warning);
  restoreFocusKey(panel, focusKey);
}
async function refreshRenderQueue() {
  const r = await api("GET", "/api/render-queue")
    .catch(() => null);
  if (r && !r.error) rqApplySnapshot(r);
  return r;
}
async function rqCancel(id) {
  const r = await api("POST", "/api/render-queue/cancel", { id })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error) {
    rqStatus("Cancel failed: " + ((r && r.error) || "no reply"));
    return;
  }
  rqApplySnapshot(r);
  rqStatus(r.note || r.reason || "Cancel requested.");
  refreshRenderQueue();
}
async function rqMove(id, delta) {
  const r = await api("POST", "/api/render-queue/move",
    { id, delta }).catch((e) => ({ error: e.message }));
  if (!r || r.error)
    rqStatus("Move failed: " + ((r && r.error) || "no reply"));
  else rqApplySnapshot(r);
}
function initRenderQueue() {
  const relBtn = $("rel-queue-render");
  if (relBtn) relBtn.addEventListener("click", queueRelightRender);
  const ccBtn = $("cc-queue-render");
  if (ccBtn) ccBtn.addEventListener("click", queueCcRender);
  const pauseBtn = $("rq-pause");
  if (pauseBtn) pauseBtn.addEventListener("click", async () => {
    const paused = !(rqSnapshot && rqSnapshot.paused);
    const r = await api("POST", "/api/render-queue/pause",
      { paused }).catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      rqStatus("Pause failed: " + ((r && r.error) || "no reply"));
      return;
    }
    rqApplySnapshot(r);
    rqStatus(paused
      ? "Queue paused — the running render (if any) finishes; " +
        "queued renders wait."
      : "Queue resumed.");
  });
  const clearBtn = $("rq-clear-history");
  if (clearBtn) clearBtn.addEventListener("click", async () => {
    if (!confirm("Clear render queue history? Finished-render " +
                 "records are removed; the renders on disk stay."))
      return;
    const r = await api("POST",
      "/api/render-queue/clear-history", {})
      .catch((e) => ({ error: e.message }));
    if (!r || r.error) {
      rqStatus("Clear failed: " + ((r && r.error) || "no reply"));
      return;
    }
    rqApplySnapshot(r);
    rqStatus(`History cleared (${r.cleared || 0} record(s)).`);
  });
  const refreshBtn = $("rq-refresh");
  if (refreshBtn) refreshBtn.addEventListener("click",
    refreshRenderQueue);
  refreshRenderQueue();
  if (!rqPollTimer)
    rqPollTimer = setInterval(() => {
      // Poll only while something is active (or not yet known):
      // an idle queue costs no requests.
      if (!rqSnapshot || (rqSnapshot.items || []).length)
        refreshRenderQueue();
    }, 1200);
}

// ---- Project file (.amvfxproj) ----
const PROJECT_FIELD_IDS = [
  "gen-input", "gen-profile", "gen-device", "gen-onnx-provider",
  "gen-onnx-fp16", "gen-speed-profile", "gen-alpha-size",
  "gen-depth-size", "gen-alpha-source", "gen-depth-polarity",
  "gen-marigold-steps", "gen-encode-preset", "gen-alpha-quality",
  "gen-keep-blinks", "gen-settings-in-output-name", "gen-start",
  "gen-end", "gen-max-width", "gen-output-mode",
  "gen-exr-companion", "gen-imgfmt", "gen-container", "gen-codec",
  "gen-crf", "gen-fps", "gen-collision", "gen-resume",
  "rel-output-mode", "rel-imgfmt", "rel-container", "rel-codec",
  "rel-crf", "rel-also-exr", "rel-custom-name", "cc-export-mode",
  "cc-match-strength", "cc-frame",
  // Bundle 24 work area rides the project (rel bar is the
  // synced copy; applyProject rebuilds the shared state).
  "rel-wa-use", "rel-wa-in", "rel-wa-out",
];
function projectStatus(msg) {
  const el = $("project-status");
  if (el) el.textContent = msg;
}
async function collectProject() {
  const fields = {};
  for (const id of PROJECT_FIELD_IDS) {
    const el = $(id);
    if (!el) continue;
    fields[id] = el.type === "checkbox" ? el.checked : el.value;
  }
  if (relTimeline) syncTimelineFromStudio();
  // Queued (not running/finished) renders ride along with their
  // payloads; opening restores them paused.
  let queued = [];
  const snap = await api("GET",
    "/api/render-queue?payloads=1").catch(() => null);
  if (snap && Array.isArray(snap.items))
    queued = snap.items.filter((i) => i.status === "queued")
      .map((i) => ({ kind: i.kind, label: i.label,
                     payload: i.payload }));
  const name = ($("project-name").value || "").trim() ||
    rqJobBase($("rel-job").value) || "Untitled project";
  return {
    kind: "amvfx-project", schema: 1, name,
    saved_at: new Date().toISOString().slice(0, 19)
      .replace("T", " "),
    app_version: (state && state.version) || "",
    workspace: {
      jobs: {
        generate_input: $("gen-input").value.trim(),
        relight_job: $("rel-job").value.trim(),
        cc_job: $("cc-job").value.trim(),
        stage_character: ($("stage-char") || {}).value || "",
        stage_background: ($("stage-plate") || {}).value || "",
        work_area_job: (bundle24.workArea &&
          bundle24.workArea.job) || "",
      },
      fields,
      relight: { settings: sliderSettings(),
                 preset: relightActivePresetId || "" },
      color: { stack: ccSerializeStack(),
               selected_preset: ccSelectedPreset || "" },
      timeline: relTimeline
        ? JSON.parse(JSON.stringify(relTimeline)) : null,
      settings: Object.fromEntries(Object.entries(
        (state && state.settings) || {}).filter(([k]) =>
        k !== "recent_projects" && k !== "cc_draft" &&
        k !== "cc_draft_parked")),
      render_queue: queued,
    },
  };
}
async function saveProject() {
  projectStatus("Validating workspace…");
  const project = await collectProject();
  const r = await api("POST", "/api/project/validate",
    { project }).catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.project) {
    projectStatus("Save failed: " +
      ((r && r.error) || "no reply from the engine"));
    showToast("Project save failed: " +
      ((r && r.error) || "no reply"), "error");
    return;
  }
  downloadJson(r.project, r.filename || "project.amvfxproj");
  const ws = r.project.workspace;
  const msg = `Saved “${r.project.name}” (${r.filename}) — ` +
    `${(ws.color.stack || []).length} CC layer(s), ` +
    `${ws.timeline ? (ws.timeline.layers || []).length +
      " timeline layer(s)" : "no timeline"}, ` +
    `${(ws.render_queue || []).length} queued render(s).` +
    ((r.warnings || []).length
      ? " ⚠ " + r.warnings.join("; ") : "");
  projectStatus(msg);
  showToast(`Project saved: ${r.filename}`, "success");
  if (typeof rememberRecentProject === "function")
    rememberRecentProject(r.project);
}
async function applyProject(project, warnings) {
  const ws = project.workspace || {};
  // Stack first: if locked layers make the user keep the current
  // chain, the whole open aborts before anything else moves.
  const stack = (ws.color && ws.color.stack) || [];
  if (!ccApplyStackEntries(stack,
        `project “${project.name}”`, false)) {
    projectStatus(`Open cancelled — current chain kept; ` +
      `project “${project.name}” was not applied.`);
    return false;
  }
  const jobs = ws.jobs || {};
  const setVal = (id, value) => {
    const el = $(id);
    if (el && value != null) el.value = value;
  };
  setVal("gen-input", jobs.generate_input || "");
  setVal("rel-job", jobs.relight_job || "");
  setVal("cc-job", jobs.cc_job || jobs.relight_job || "");
  setVal("stage-char", jobs.stage_character || "");
  setVal("stage-plate", jobs.stage_background || "");
  for (const [id, value] of Object.entries(ws.fields || {})) {
    const el = $(id);
    if (!el) continue;
    if (el.type === "checkbox") el.checked = value === true;
    else el.value = value;
  }
  if (typeof syncFormatOptions === "function") {
    syncFormatOptions("gen");
    syncFormatOptions("rel");
  }
  // Restore the render work area as state, not just field
  // values: payloads read bundle24.workArea, and its job is
  // the project's job (another job still renders whole).
  if (ws.fields && ("rel-wa-use" in ws.fields)) {
    const start = Math.max(0,
      (Math.floor(Number(ws.fields["rel-wa-in"])) || 1) - 1);
    const end = Math.max(start,
      (Math.floor(Number(ws.fields["rel-wa-out"])) || 1) - 1);
    bundle24.workArea = {
      // The job the range was set on; older projects without
      // work_area_job keep the previous cc-else-relight guess.
      job: jobs.work_area_job || jobs.cc_job ||
        jobs.relight_job || "",
      use: ws.fields["rel-wa-use"] === true,
      start, end };
    if (typeof syncWorkAreaUi === "function")
      syncWorkAreaUi();
  }
  const relight = ws.relight || {};
  if (relight.settings)
    applySettingsToSliders(relight.settings,
      project.name, relight.preset || "");
  ccSelectedPreset = (ws.color &&
    ws.color.selected_preset) || "";
  relTimeline = ws.timeline
    ? JSON.parse(JSON.stringify(ws.timeline)) : null;
  relTimelineSelected = relTimeline &&
    (relTimeline.layers || []).length
    ? relTimeline.layers[relTimeline.layers.length - 1].id : "";
  if ($("rel-timeline-name") && relTimeline)
    $("rel-timeline-name").value = relTimeline.name || "";
  renderTimeline();
  if (typeof refreshTimelineLibrary === "function")
    refreshTimelineLibrary();
  const settings = ws.settings || {};
  if (Object.keys(settings).length)
    await saveSettings(settings).catch(() => {});
  // Queued renders restore PAUSED: opening a project must never
  // start rendering on its own.
  const queued = ws.render_queue || [];
  let restored = 0;
  if (queued.length) {
    await api("POST", "/api/render-queue/pause",
      { paused: true }).catch(() => null);
    for (const entry of queued) {
      const r = await api("POST", "/api/render-queue/add",
        entry).catch(() => null);
      if (r && r.item) restored += 1;
    }
    refreshRenderQueue();
  }
  $("project-name").value = project.name || "";
  if (typeof ccJobChanged === "function") ccJobChanged();
  scheduleCcPreview();
  if (typeof liveRelight === "function") liveRelight();
  const msg = `Opened “${project.name}” — ` +
    `${stack.length} CC layer(s), ` +
    `${relTimeline ? (relTimeline.layers || []).length +
      " timeline layer(s)" : "no timeline"}` +
    (restored ? `, ${restored} queued render(s) restored ` +
      "PAUSED (Resume queue on Home to run them)" : "") +
    ". Settings from the project are now active." +
    ((warnings || []).length
      ? " ⚠ " + warnings.join("; ") : "");
  projectStatus(msg);
  showToast(`Project opened: ${project.name}`, "success");
  return true;
}
async function openProjectText(text, filename) {
  const r = await api("POST", "/api/project/validate",
    { text }).catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.project) {
    projectStatus("Open failed: " +
      ((r && r.error) || "no reply from the engine") +
      (filename ? ` (${filename})` : ""));
    showToast("Project open failed: " +
      ((r && r.error) || "no reply"), "error");
    return false;
  }
  const applied = await applyProject(r.project,
    r.warnings || []);
  if (applied &&
      typeof rememberRecentProject === "function")
    rememberRecentProject(r.project);
  return applied;
}
async function openProjectFile(file) {
  if (!file) return;
  let text;
  try { text = await file.text(); }
  catch (e) {
    projectStatus("Could not read that file: " + e.message);
    return;
  }
  openProjectText(text, file.name);
}
function initProject() {
  const saveBtn = $("project-save");
  if (saveBtn) saveBtn.addEventListener("click", saveProject);
  const openBtn = $("project-open");
  const fileInput = $("project-file");
  if (openBtn && fileInput)
    openBtn.addEventListener("click", () => fileInput.click());
  if (fileInput) fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    openProjectFile(file);
  });
  const panel = $("project-panel");
  if (panel) {
    panel.addEventListener("dragover", (e) => {
      e.preventDefault();
      panel.classList.add("drop-target");
    });
    panel.addEventListener("dragleave", () =>
      panel.classList.remove("drop-target"));
    panel.addEventListener("drop", (e) => {
      e.preventDefault();
      panel.classList.remove("drop-target");
      const file = e.dataTransfer.files &&
        e.dataTransfer.files[0];
      if (file) openProjectFile(file);
      else projectStatus(
        "Drop a .amvfxproj file here, or use Open project…");
    });
  }
}

// ---- Match frame to reference image (drag-drop) ----
async function referenceDataUrl(file) {
  const buf = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < buf.length; i += 0x8000)
    binary += String.fromCharCode.apply(null,
      buf.subarray(i, i + 0x8000));
  return `data:${file.type || "image/png"};base64,` +
    btoa(binary);
}
async function importReferenceFile(file) {
  if (!file) return null;
  if (file.type && !file.type.startsWith("image/")) {
    galleryStatus(`“${file.name}” is not an image — drop a ` +
      "PNG/JPEG/WebP reference to match to.");
    return null;
  }
  galleryStatus(`Importing reference “${file.name}”…`);
  const path = (window.amvfx && window.amvfx.pathForFile &&
    window.amvfx.pathForFile(file)) || file.path || "";
  const body = path
    ? { path, name: file.name.replace(/\.[^.]+$/, "") }
    : { data_url: await referenceDataUrl(file),
        name: file.name.replace(/\.[^.]+$/, "") };
  const r = await api("POST", "/api/gallery/reference", body)
    .catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.still) {
    galleryStatus("Reference import failed: " +
      ((r && r.error) || "no reply"));
    showToast("Reference import failed: " +
      ((r && r.error) || "no reply"), "error");
    return null;
  }
  ccStills = r.stills || ccStills;
  renderGalleryStills();
  const still = ccStills.find((s) => s.id === r.still.id) ||
    r.still;
  if (!ccJob()) {
    galleryStatus(`Reference “${still.name}” saved to the ` +
      "gallery — pick a job folder, then Match to still " +
      "estimates the grade toward it.");
    return still;
  }
  galleryStatus(`Reference “${still.name}” imported — ` +
    "matching this frame to it…");
  await matchToStill(still);
  return still;
}
function initReferenceDrop() {
  const zone = $("cc-reference-drop");
  const input = $("cc-reference-file");
  if (!zone) return;
  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("drop-target");
  });
  zone.addEventListener("dragleave", () =>
    zone.classList.remove("drop-target"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    zone.classList.remove("drop-target");
    const file = e.dataTransfer.files &&
      e.dataTransfer.files[0];
    if (file) importReferenceFile(file);
    else galleryStatus(
      "Drop an image file to match this frame to it.");
  });
  zone.addEventListener("click", (e) => {
    if (input && e.target !== input) input.click();
  });
  zone.addEventListener("keydown", (e) => {
    if ((e.key === "Enter" || e.key === " ") && input) {
      e.preventDefault();
      input.click();
    }
  });
  if (input) input.addEventListener("change", () => {
    const file = input.files && input.files[0];
    input.value = "";
    importReferenceFile(file);
  });
}
initRenderQueue();
initProject();
initReferenceDrop();


// ---- Bundle 21: resizable studio panels, focus preview,
// preview guides, Relight reference frame ---------------------
// Splitters between the Looks | preview | Tools columns in both
// studios (drag, arrow keys, double-click reset), persisted in
// settings.studio_layout (engine-clamped widths + guides mode;
// partial patches compose like panel_states). Focus preview
// hides the side columns + chain/timeline for a preview-first
// room (Esc exits; session-only so a restart never reopens with
// panels hidden). Guides (safe margins / thirds / centre) draw
// over the letterboxed image box, not the stage, and follow
// preview zoom. The Relight reference frame freezes the current
// relit (or source, named as such) frame — or a picked image —
// and wipes it against the live preview; session-only, never
// rendered into output.
const STUDIO_SPLITTERS = [
  { key: "cc_left", grid: ".cc-grid", side: "left",
    cssVar: "--cc-left-w", def: 250, min: 180, max: 460,
    label: "Color Correction Looks column width" },
  { key: "cc_right", grid: ".cc-grid", side: "right",
    cssVar: "--cc-right-w", def: 350, min: 260, max: 560,
    label: "Color Correction Tools column width" },
  { key: "rel_left", grid: ".mbl-grid", side: "left",
    cssVar: "--rel-left-w", def: 240, min: 180, max: 460,
    label: "Relight Looks column width" },
  { key: "rel_right", grid: ".mbl-grid", side: "right",
    cssVar: "--rel-right-w", def: 340, min: 260, max: 560,
    label: "Relight Tools column width" },
];
const STUDIO_GUIDES_MODES = ["off", "safe", "thirds", "centre",
  "all"];
let studioLayout = {};
let studioLayoutPending = {};
let studioLayoutSaveTimer = null;
const studioFocus = { cc: false, rel: false };

function clampStudioWidth(cfg, value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return cfg.def;
  return Math.max(cfg.min, Math.min(cfg.max, Math.round(n)));
}
function cleanStudioLayout(raw) {
  const out = {};
  if (!raw || typeof raw !== "object") return out;
  for (const cfg of STUDIO_SPLITTERS)
    if (raw[cfg.key] !== undefined && raw[cfg.key] !== null)
      out[cfg.key] = clampStudioWidth(cfg, raw[cfg.key]);
  if (STUDIO_GUIDES_MODES.includes(raw.guides))
    out.guides = raw.guides;
  return out;
}
function queueStudioLayoutSave(patch) {
  Object.assign(studioLayout, patch);
  Object.assign(studioLayoutPending, patch);
  if (state.settings) state.settings.studio_layout =
    { ...studioLayout };
  clearTimeout(studioLayoutSaveTimer);
  studioLayoutSaveTimer = setTimeout(() => {
    if (!workspaceReady) return;  // flushed by applyStudioLayout
    const send = { ...studioLayoutPending };
    studioLayoutPending = {};
    if (!Object.keys(send).length) return;
    saveSettings({ studio_layout: send }).catch((e) =>
      showToast("Panel layout could not be saved: " +
        e.message, "warning"));
  }, 400);
}
function applyStudioLayout(raw) {
  // A drag that beat the first status reply is newer than the
  // saved layout it would otherwise be overwritten by.
  studioLayout = { ...cleanStudioLayout(raw),
                   ...studioLayoutPending };
  for (const cfg of STUDIO_SPLITTERS) {
    const grid = document.querySelector(cfg.grid);
    if (!grid) continue;
    if (studioLayout[cfg.key] !== undefined)
      grid.style.setProperty(cfg.cssVar,
        studioLayout[cfg.key] + "px");
    else grid.style.removeProperty(cfg.cssVar);
    const splitter = grid.querySelector(
      `.studio-splitter[data-layout-key="${cfg.key}"]`);
    if (splitter) splitter.setAttribute("aria-valuenow",
      String(studioLayout[cfg.key] ?? cfg.def));
  }
  setGuidesMode(studioLayout.guides || "off", false);
  if (workspaceReady && Object.keys(studioLayoutPending).length)
    queueStudioLayoutSave({});
}
function setStudioColumnWidth(cfg, value, save) {
  const width = clampStudioWidth(cfg, value);
  const grid = document.querySelector(cfg.grid);
  if (grid) {
    grid.style.setProperty(cfg.cssVar, width + "px");
    const splitter = grid.querySelector(
      `.studio-splitter[data-layout-key="${cfg.key}"]`);
    if (splitter)
      splitter.setAttribute("aria-valuenow", String(width));
  }
  if (save) queueStudioLayoutSave({ [cfg.key]: width });
  else studioLayout[cfg.key] = width;
  syncAllGuidesFrames();
  return width;
}
function buildStudioSplitters() {
  for (const cfg of STUDIO_SPLITTERS) {
    const grid = document.querySelector(cfg.grid);
    if (!grid || grid.querySelector(
        `.studio-splitter[data-layout-key="${cfg.key}"]`))
      continue;
    const columns = [...grid.children].filter(
      (el) => !el.classList.contains("studio-splitter"));
    if (columns.length < 3) continue;
    const splitter = document.createElement("div");
    splitter.className = "studio-splitter";
    splitter.dataset.layoutKey = cfg.key;
    splitter.tabIndex = 0;
    splitter.setAttribute("role", "separator");
    splitter.setAttribute("aria-orientation", "vertical");
    splitter.setAttribute("aria-label", cfg.label +
      " — drag, or use arrow keys; double-click resets");
    splitter.setAttribute("aria-valuemin", String(cfg.min));
    splitter.setAttribute("aria-valuemax", String(cfg.max));
    splitter.setAttribute("aria-valuenow",
      String(studioLayout[cfg.key] ?? cfg.def));
    splitter.title = "Drag to resize · arrow keys nudge · " +
      "double-click resets";
    if (cfg.side === "left") columns[0].after(splitter);
    else columns[columns.length - 1].before(splitter);
    grid.classList.add("has-splitters");
    let drag = null;
    splitter.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      const column = cfg.side === "left"
        ? splitter.previousElementSibling
        : splitter.nextElementSibling;
      const measured = column
        ? column.getBoundingClientRect().width : 0;
      drag = { id: e.pointerId, x: e.clientX,
        width: measured > 0 ? measured
          : (studioLayout[cfg.key] ?? cfg.def) };
      splitter.classList.add("dragging");
      try { splitter.setPointerCapture(e.pointerId); }
      catch (err) { /* capture is best-effort */ }
      e.preventDefault();
    });
    splitter.addEventListener("pointermove", (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.x;
      setStudioColumnWidth(cfg,
        drag.width + (cfg.side === "left" ? dx : -dx), false);
    });
    const endDrag = (e) => {
      if (!drag || e.pointerId !== drag.id) return;
      drag = null;
      splitter.classList.remove("dragging");
      queueStudioLayoutSave(
        { [cfg.key]: studioLayout[cfg.key] ?? cfg.def });
    };
    splitter.addEventListener("pointerup", endDrag);
    splitter.addEventListener("pointercancel", endDrag);
    splitter.addEventListener("dblclick", () =>
      setStudioColumnWidth(cfg, cfg.def, true));
    splitter.addEventListener("keydown", (e) => {
      const current = studioLayout[cfg.key] ?? cfg.def;
      const step = e.shiftKey ? 32 : 8;
      let next = null;
      if (e.key === "ArrowRight")
        next = current + (cfg.side === "left" ? step : -step);
      else if (e.key === "ArrowLeft")
        next = current + (cfg.side === "left" ? -step : step);
      else if (e.key === "Home") next = cfg.min;
      else if (e.key === "End") next = cfg.max;
      else if (e.key === "Enter") next = cfg.def;
      if (next === null) return;
      e.preventDefault();
      setStudioColumnWidth(cfg, next, true);
    });
  }
}

// Focus preview: one room, preview first. The toolbar that
// holds the exit button stays visible in both studios.
function setStudioFocus(which, on) {
  studioFocus[which] = !!on;
  const root = which === "cc"
    ? document.querySelector(".cc-studio")
    : document.querySelector("#section-relight .panel");
  if (root) root.classList.toggle("focus-preview", !!on);
  const btn = $(which === "cc" ? "cc-focus-preview"
                               : "rel-focus-preview");
  if (btn) {
    btn.setAttribute("aria-pressed", String(!!on));
    btn.textContent = on ? "Exit focus" : "Focus preview";
  }
  // The stage just changed size: guides re-fit the image box
  // and zoom pan clamps re-apply to the new stage.
  setTimeout(() => {
    syncAllGuidesFrames();
    const ctl = which === "cc"
      ? (typeof ccZoomCtl !== "undefined" ? ccZoomCtl : null)
      : (typeof relZoomCtl !== "undefined" ? relZoomCtl : null);
    if (ctl) ctl.apply();
  }, 0);
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (/INPUT|TEXTAREA|SELECT/.test(
      (e.target && e.target.tagName) || "")) return;
  if (!$("palette-overlay").hidden ||
      !$("shortcuts-overlay").hidden) return;
  const active = document.querySelector(".section.active");
  const which = active && active.id === "section-color" ? "cc"
    : active && active.id === "section-relight" ? "rel" : "";
  if (which && studioFocus[which]) {
    e.preventDefault();
    setStudioFocus(which, false);
  }
});

// Preview guides: the frame tracks the letterboxed image box
// (object-fit: contain), so safe margins mean the picture's
// margins at any stage aspect; zoom transforms the overlay
// with the media (it is in both PreviewZoom media lists).
const GUIDES_STAGES = [
  { which: "rel", stage: "rel-stage", overlay: "rel-guides-overlay",
    media: ["rel-overlay", "rel-reference-overlay",
            "rel-frame", "rel-video"] },
  { which: "cc", stage: "cc-stage", overlay: "cc-guides-overlay",
    media: ["cc-after", "cc-before", "cc-grade-b",
            "cc-still-overlay"] },
];
function guidesContentBox(stageW, stageH, naturalW, naturalH) {
  if (!stageW || !stageH || !naturalW || !naturalH)
    return { left: 0, top: 0, width: 100, height: 100 };
  const scale = Math.min(stageW / naturalW, stageH / naturalH);
  const width = naturalW * scale / stageW * 100;
  const height = naturalH * scale / stageH * 100;
  return { left: (100 - width) / 2, top: (100 - height) / 2,
           width, height };
}
function syncGuidesFrame(spec) {
  const stage = $(spec.stage), overlay = $(spec.overlay);
  if (!stage || !overlay) return;
  const frame = overlay.querySelector(".guides-frame");
  if (!frame) return;
  const rect = stage.getBoundingClientRect();
  let natural = null;
  for (const id of spec.media) {
    const el = $(id);
    if (!el || el.hidden) continue;
    const w = el.naturalWidth || el.videoWidth || 0;
    const h = el.naturalHeight || el.videoHeight || 0;
    if (w && h) { natural = { w, h }; break; }
  }
  const box = guidesContentBox(rect.width, rect.height,
    natural && natural.w, natural && natural.h);
  frame.style.left = box.left + "%";
  frame.style.top = box.top + "%";
  frame.style.width = box.width + "%";
  frame.style.height = box.height + "%";
}
function syncAllGuidesFrames() {
  for (const spec of GUIDES_STAGES) syncGuidesFrame(spec);
}
function setGuidesMode(mode, save) {
  if (!STUDIO_GUIDES_MODES.includes(mode)) mode = "off";
  for (const id of ["cc-guides", "rel-guides"]) {
    const select = $(id);
    if (select) select.value = mode;
  }
  for (const spec of GUIDES_STAGES) {
    const overlay = $(spec.overlay);
    if (!overlay) continue;
    overlay.hidden = mode === "off";
    overlay.dataset.mode = mode;
  }
  syncAllGuidesFrames();
  if (save) queueStudioLayoutSave({ guides: mode });
  else studioLayout.guides = mode;
}

// Relight reference frame: freeze / pick, wipe vs live, hold
// to view it full. Session-only by design (see header note).
let relReference = null;   // {src, name}
function relReferenceStatus(msg) {
  const el = $("rel-reference-name");
  if (el) el.textContent = msg;
}
function applyReferenceWipe() {
  const overlay = $("rel-reference-overlay");
  const wipe = $("rel-reference-wipe");
  const label = $("rel-reference-label");
  if (!overlay || !relReference) return;
  const v = Math.min(100, Math.max(0,
    Number(wipe && wipe.value) || 0));
  overlay.style.clipPath = `inset(0 ${100 - v}% 0 0)`;
  if (label) label.style.left = v + "%";
}
function setRelReference(src, refName) {
  relReference = { src, name: refName };
  const overlay = $("rel-reference-overlay");
  const label = $("rel-reference-label");
  const bar = $("rel-reference-bar");
  overlay.src = src;
  overlay.hidden = false;
  label.hidden = false;
  label.textContent = `Reference: ${refName} | live →`;
  if (bar) bar.hidden = false;
  relReferenceStatus(`Reference “${refName}” — wipe compares it ` +
    "against the live relight; it is never rendered into " +
    "output and clears on restart.");
  applyReferenceWipe();
  if (typeof relZoomCtl !== "undefined" && relZoomCtl)
    relZoomCtl.apply();
  syncAllGuidesFrames();
}
function clearRelReference(say) {
  relReference = null;
  const overlay = $("rel-reference-overlay");
  const label = $("rel-reference-label");
  const bar = $("rel-reference-bar");
  if (overlay) {
    overlay.hidden = true;
    overlay.removeAttribute("src");
    overlay.style.clipPath = "";
  }
  if (label) label.hidden = true;
  if (bar) bar.hidden = true;
  if (say) $("rel-status").textContent =
    "Reference frame cleared — live preview only.";
}
function captureRelReference() {
  const frameNo = (typeof relPlayer !== "undefined" && relPlayer
    ? relPlayer.frame : 0) + 1;
  const overlay = $("rel-overlay");
  if (overlay && !overlay.hidden &&
      overlay.getAttribute("src")) {
    setRelReference(overlay.src, `relit frame ${frameNo}`);
    return true;
  }
  const frame = $("rel-frame");
  if (frame && !frame.hidden && frame.getAttribute("src")) {
    setRelReference(frame.src,
      `source frame ${frameNo} (no live relight overlay)`);
    return true;
  }
  const video = $("rel-video");
  if (video && !video.hidden && video.videoWidth) {
    try {
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      setRelReference(canvas.toDataURL("image/png"),
        `video frame ${frameNo} (source, not relit)`);
      return true;
    } catch (err) {
      $("rel-status").textContent =
        "Could not freeze the video frame (" + err.message +
        ") — pick a reference image instead.";
      return false;
    }
  }
  $("rel-status").textContent =
    "Nothing to freeze yet — pick a job folder and let the " +
    "live preview paint a frame, or pick a reference image.";
  return false;
}
function pickRelReferenceFile(file) {
  if (!file) return;
  if (file.type && !file.type.startsWith("image/")) {
    $("rel-status").textContent = `“${file.name}” is not an ` +
      "image — pick a PNG/JPEG/WebP reference frame.";
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    const probe = new Image();
    probe.onload = () => setRelReference(String(reader.result),
      file.name.replace(/\.[^.]+$/, ""));
    probe.onerror = () => {
      $("rel-status").textContent = `“${file.name}” could ` +
        "not be decoded as an image — reference unchanged.";
    };
    probe.src = String(reader.result);
  };
  reader.onerror = () => {
    $("rel-status").textContent =
      `Could not read “${file.name}” — reference unchanged.`;
  };
  reader.readAsDataURL(file);
}

function initStudioPanels() {
  buildStudioSplitters();
  // Relight toolbar: guides + focus + reference controls join
  // Live / Render / Scopes in the centre toolbar.
  const toolbar = $("rel-centre-toolbar");
  if (toolbar && !$("rel-guides")) {
    const guidesLabel = document.createElement("label");
    guidesLabel.className = "check studio-guides-label";
    guidesLabel.innerHTML = "Guides " +
      "<select id=\"rel-guides\" aria-label=\"Preview guides\">" +
      "<option value=\"off\" selected>Off</option>" +
      "<option value=\"safe\">Safe margins</option>" +
      "<option value=\"thirds\">Rule of thirds</option>" +
      "<option value=\"centre\">Centre cross</option>" +
      "<option value=\"all\">All guides</option></select>";
    const focusBtn = document.createElement("button");
    focusBtn.type = "button";
    focusBtn.id = "rel-focus-preview";
    focusBtn.textContent = "Focus preview";
    focusBtn.setAttribute("aria-pressed", "false");
    focusBtn.title = "Focus the preview — hide Looks, Tools " +
      "and the timeline (Esc brings them back)";
    const setBtn = document.createElement("button");
    setBtn.type = "button";
    setBtn.id = "rel-reference-set";
    setBtn.textContent = "Set reference";
    setBtn.title = "Freeze the current frame as a comparison " +
      "reference and wipe it against the live relight";
    const pickBtn = document.createElement("button");
    pickBtn.type = "button";
    pickBtn.id = "rel-reference-pick";
    pickBtn.textContent = "Reference image…";
    pickBtn.title = "Pick an image file as the comparison " +
      "reference frame";
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.id = "rel-reference-file";
    fileInput.accept =
      "image/png,image/jpeg,image/webp,image/bmp";
    fileInput.hidden = true;
    fileInput.setAttribute("aria-label",
      "Choose a reference image");
    toolbar.append(guidesLabel, focusBtn, setBtn, pickBtn,
      fileInput);
    focusBtn.addEventListener("click", () =>
      setStudioFocus("rel", !studioFocus.rel));
    setBtn.addEventListener("click", captureRelReference);
    pickBtn.addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", () => {
      const file = fileInput.files && fileInput.files[0];
      fileInput.value = "";
      pickRelReferenceFile(file);
    });
    // Reference bar under the toolbar (hidden until set).
    const bar = document.createElement("div");
    bar.id = "rel-reference-bar";
    bar.className = "reference-bar";
    bar.hidden = true;
    bar.innerHTML =
      "<span id=\"rel-reference-name\" class=\"hint\" " +
      "role=\"status\" aria-live=\"polite\"></span>" +
      "<label class=\"reference-wipe-label\">Wipe " +
      "<input type=\"range\" id=\"rel-reference-wipe\" min=\"0\" " +
      "max=\"100\" value=\"50\" " +
      "aria-label=\"Reference compare wipe position\"></label>" +
      "<button type=\"button\" id=\"rel-reference-hold\" " +
      "aria-pressed=\"false\" title=\"Hold to view the full " +
      "reference frame\">Hold for Reference</button>" +
      "<button type=\"button\" id=\"rel-reference-clear\">" +
      "Clear reference</button>";
    toolbar.after(bar);
    $("rel-reference-wipe").addEventListener("input",
      applyReferenceWipe);
    $("rel-reference-clear").addEventListener("click", () =>
      clearRelReference(true));
    const hold = $("rel-reference-hold");
    const holdOn = () => {
      if (!relReference) return;
      $("rel-reference-overlay").style.clipPath = "inset(0)";
      $("rel-reference-label").hidden = true;
      hold.setAttribute("aria-pressed", "true");
    };
    const holdOff = () => {
      if (!relReference) return;
      $("rel-reference-label").hidden = false;
      hold.setAttribute("aria-pressed", "false");
      applyReferenceWipe();
    };
    hold.addEventListener("pointerdown", holdOn);
    hold.addEventListener("pointerup", holdOff);
    hold.addEventListener("pointerleave", holdOff);
    hold.addEventListener("keydown", (e) => {
      if ((e.key === "Enter" || e.key === " ") && !e.repeat) {
        e.preventDefault(); holdOn();
      }
    });
    hold.addEventListener("keyup", (e) => {
      if (e.key === "Enter" || e.key === " ") holdOff();
    });
    hold.addEventListener("blur", holdOff);
  }
  for (const id of ["cc-guides", "rel-guides"]) {
    const select = $(id);
    if (select && !select.dataset.guidesWired) {
      select.dataset.guidesWired = "1";
      select.addEventListener("change", () =>
        setGuidesMode(select.value, true));
    }
  }
  const ccFocus = $("cc-focus-preview");
  if (ccFocus && !ccFocus.dataset.focusWired) {
    ccFocus.dataset.focusWired = "1";
    ccFocus.addEventListener("click", () =>
      setStudioFocus("cc", !studioFocus.cc));
  }
  // Guides re-fit when the stage or the picture changes size.
  window.addEventListener("resize", syncAllGuidesFrames);
  for (const spec of GUIDES_STAGES) {
    const stage = $(spec.stage);
    if (stage && typeof ResizeObserver !== "undefined")
      new ResizeObserver(syncAllGuidesFrames).observe(stage);
    for (const id of spec.media) {
      const el = $(id);
      if (el) {
        el.addEventListener("load", syncAllGuidesFrames);
        el.addEventListener("loadedmetadata",
          syncAllGuidesFrames);
      }
    }
  }
  applyStudioLayout(studioLayout);
}
initStudioPanels();
initBundle22();


// ---- Bundle 23: CC transport, Relight<->CC frame sync,
// drop-anywhere routing, recent projects ----------------------
// Audit vs docs/UI_RESEARCH_2026-12-20.md §8 + the redo
// summary: Color Correction previewed ONE typed frame number
// (no play/step/scrub, no job length/fps, arrows did nothing
// outside the chain); Relight and CC shared a job path but not
// a playhead (scrub Relight, open CC, frame copied once --
// then they drifted); dropping a clip anywhere except the
// Generate player navigated the window away from the app; and
// a saved/opened project left no trace on Home to reopen.
// Playback truth: each CC frame is an engine render of the
// chain, coalesced latest-wins like live relight, so a heavy
// chain skips display frames instead of falling behind -- the
// transport note says so, and the readout always names the
// frame asked for.
function studioFrameSyncOn() {
  const box = $("cc-sync-relight");
  if (box) return !!box.checked;
  return !(state.settings &&
           state.settings.studio_frame_sync === false);
}
function ccKnownCount() {
  return bundle23.ccInfo && bundle23.ccInfo.count
    ? bundle23.ccInfo.count : 0;
}
function ccClampFrame(frame) {
  let n = Math.floor(Number(frame) || 0);
  if (!Number.isFinite(n) || n < 0) n = 0;
  const count = ccKnownCount();
  if (count) n = Math.min(n, count - 1);
  return n;
}
function ccTransportRender() {
  const seek = $("cc-seek"), time = $("cc-time"),
        play = $("cc-play");
  if (!seek || !time || !play) return;
  const frame = ccFrame(), count = ccKnownCount();
  const fps = bundle23.ccInfo && bundle23.ccInfo.fps
    ? bundle23.ccInfo.fps : 24;
  seek.max = String(Math.max(0, count - 1));
  seek.disabled = count < 2;
  if (document.activeElement !== seek)
    seek.value = String(Math.min(frame, Math.max(0, count - 1)));
  seek.setAttribute("aria-valuetext", count
    ? `frame ${frame + 1} of ${count}, timecode ` +
      formatTimecode(frame, fps)
    : `frame ${frame + 1}, job length unknown`);
  time.textContent = !ccJob()
    ? `frame ${frame + 1} — pick a job folder`
    : count
      ? `${formatTimecode(frame, fps)} / ` +
        `${formatTimecode(count, fps)} · frame ` +
        `${frame + 1}/${count} · ${formatFps(fps)} fps`
      : `frame ${frame + 1} · job length unknown — ` +
        "stepping still works, seek/play need a frame count";
  play.textContent = bundle23.ccPlaying ? "⏸" : "▶";
  play.setAttribute("aria-pressed",
                    String(!!bundle23.ccPlaying));
  play.setAttribute("aria-label",
                    bundle23.ccPlaying ? "Pause" : "Play");
  play.title = bundle23.ccPlaying ? "Pause (Space)"
                                  : "Play (Space)";
  play.disabled = !bundle23.ccPlaying && count < 2;
  const atStart = frame <= 0;
  const atEnd = !!count && frame >= count - 1;
  for (const [id, off] of [["cc-back10", atStart],
                           ["cc-prev-frame", atStart],
                           ["cc-next-frame", atEnd],
                           ["cc-fwd10", atEnd]]) {
    const btn = $(id);
    if (btn) btn.disabled = off;
  }
}
async function refreshCcJobInfo(jobOverride, infoOverride) {
  const job = (jobOverride !== undefined
    ? String(jobOverride || "") : ccJob()).trim();
  if (!job) {
    bundle23.ccInfo = null;
    ccTransportRender();
    return null;
  }
  if (infoOverride && typeof infoOverride === "object") {
    bundle23.ccInfo = { job, count: infoOverride.count ||
      (infoOverride.frames || []).length || 0,
      fps: infoOverride.fps || 24,
      kind: infoOverride.kind || "" };
    // A shorter new job must not leave the playhead past its
    // end (the preview would clamp silently and lie).
    if (ccKnownCount() && ccFrame() >= ccKnownCount())
      $("cc-frame").value = ccKnownCount() - 1;
    ccTransportRender();
    return bundle23.ccInfo;
  }
  if (bundle23.ccInfo && bundle23.ccInfo.job === job)
    return bundle23.ccInfo;
  const token = ++bundle23.ccInfoToken;
  let r = null;
  try {
    r = await api("GET", "/api/job-frames?job_dir=" +
                  encodeURIComponent(job));
  } catch (e) { r = null; }
  if (token !== bundle23.ccInfoToken || ccJob() !== job)
    return bundle23.ccInfo;  // a newer job won
  bundle23.ccInfo = { job,
    count: (r && (r.count ||
      (r.frames || []).length)) || 0,
    fps: (r && r.fps) || 24, kind: (r && r.kind) || "" };
  if (ccKnownCount() && ccFrame() >= ccKnownCount())
    $("cc-frame").value = ccKnownCount() - 1;
  ccTransportRender();
  return bundle23.ccInfo;
}
function ccJobChanged() {
  // New job: playback of the old job stops, length/fps are
  // re-read, and with sync on Relight loads the same job so
  // its playhead can follow (it used to keep the old clip).
  ccPausePlayback("");
  bundle23.ccInfo = null;
  refreshCcJobInfo();
  ccTransportRender();
  const job = ccJob();
  if (studioFrameSyncOn() && job &&
      $("rel-job").value.trim() === job &&
      typeof loadRelightSequence === "function" &&
      (typeof relPlayer === "undefined" || !relPlayer ||
       relPlayer.mode === "none"))
    loadRelightSequence();
}
function seekRelightToFrame(frame) {
  if (typeof relPlayer === "undefined" || !relPlayer) return;
  if ($("rel-job").value.trim() !== ccJob()) return;
  if (relPlayer.frame === frame &&
      relPlayer.mode !== "none") return;
  bundle23.suppressRelightRender = true;
  const done = () => {
    bundle23.suppressRelightRender = false;
  };
  if (relPlayer.mode === "sequence") {
    const pending = relPlayer.seekFrame(frame);
    if (pending && pending.then) pending.then(done, done);
    else done();
  } else if (relPlayer.mode === "video" &&
             relPlayer.video.duration) {
    relPlayer.video.currentTime = Math.min(
      lastFrameTime(relPlayer.video.duration, relPlayer.fps),
      Math.max(0, frame / relPlayer.fps));
    // timeupdate fires async; hold suppression briefly so the
    // synced move does not render a relight frame.
    setTimeout(done, 350);
  } else done();
}
function ccSetFrame(frame, opts) {
  opts = opts || {};
  const next = ccClampFrame(frame);
  $("cc-frame").value = next;
  ccTransportRender();
  if (typeof ccSyncWindowOverlay === "function")
    ccSyncWindowOverlay();
  if (opts.sync !== false && studioFrameSyncOn() &&
      !bundle23.syncing) {
    bundle23.syncing = true;
    try { seekRelightToFrame(next); }
    finally { bundle23.syncing = false; }
  }
  if (opts.preview === false) return next;
  // Frame moves render directly (coalesced latest-wins inside
  // runCcPreview), never through scheduleCcPreview: that path
  // notes an undo step and autosaves the draft, and scrubbing
  // is neither a chain edit nor a draft worth saving per frame.
  clearTimeout(bundle23.ccPreviewTimer);
  if (opts.debounce) {
    bundle23.ccPreviewTimer =
      setTimeout(runCcPreview, opts.debounce);
  } else runCcPreview();
  return next;
}
function ccStepFrame(delta) {
  ccPausePlayback("");
  return ccSetFrame(ccFrame() + delta);
}
function ccPausePlayback(reason) {
  if (!bundle23.ccPlaying) return false;
  bundle23.ccPlaying = false;
  clearTimeout(bundle23.ccPlayTimer);
  ccTransportRender();
  if (reason)
    ccStatus("Preview playback paused (" + reason +
             ") — your place is kept; press Play to resume.");
  return true;
}
function ccPlayAnchor() {
  // Deadline playback like the sequence player: anchor at
  // (frame, wall time), compute the frame due now, skip stale
  // frames. A slow chain render therefore drops display
  // frames instead of playing in slow motion.
  const count = ccKnownCount();
  const fps = bundle23.ccInfo && bundle23.ccInfo.fps
    ? bundle23.ccInfo.fps : 24;
  const speed = Number(($("cc-play-speed") || {}).value) || 1;
  const anchorFrame = ccFrame(), anchorTime = performance.now();
  clearTimeout(bundle23.ccPlayTimer);
  const tick = () => {
    if (!bundle23.ccPlaying) return;
    const due = sequenceDueFrame(anchorFrame,
      performance.now() - anchorTime, fps, speed, count,
      !!($("cc-loop") && $("cc-loop").checked));
    if (due < 0) {
      ccSetFrame(count - 1);
      ccPausePlayback("");
      ccStatus("Playback finished at the last frame — " +
               "press Play to watch again, or tick Loop.");
      return;
    }
    if (due !== ccFrame()) ccSetFrame(due);
    const frameMs = 1000 / (fps * speed);
    const elapsed = performance.now() - anchorTime;
    const wait = Math.max(1,
      (Math.floor(elapsed / frameMs) + 1) * frameMs - elapsed);
    bundle23.ccPlayTimer = setTimeout(tick, wait);
  };
  bundle23.ccPlayTimer =
    setTimeout(tick, 1000 / (fps * speed));
}
async function ccTogglePlayback() {
  if (bundle23.ccPlaying) {
    ccPausePlayback("");
    ccStatus(`Playback paused at frame ${ccFrame() + 1}` +
      (ccKnownCount() ? ` of ${ccKnownCount()}` : "") + ".");
    return false;
  }
  if (!ccJob()) {
    ccStatus("Pick a job folder first — playback grades its " +
             "frames with your chain.");
    return false;
  }
  await refreshCcJobInfo();
  if (ccKnownCount() < 2) {
    ccStatus("Nothing to play yet — this job reports " +
      (ccKnownCount() === 1 ? "a single frame"
                            : "no frame count") +
      "; stepping and Preview still work.");
    ccTransportRender();
    return false;
  }
  // One engine, one playback: Relight playing at the same
  // time would fight this for renders frame by frame.
  if (typeof relPlayer !== "undefined" && relPlayer &&
      relPlayer.playing) relPlayer.pause();
  if (ccFrame() >= ccKnownCount() - 1 &&
      !($("cc-loop") && $("cc-loop").checked))
    ccSetFrame(0, { preview: false });
  bundle23.ccPlaying = true;
  ccTransportRender();
  ccStatus("Playing — each frame renders through the " +
    "engine with your chain; a heavy chain may skip " +
    "display frames rather than fall behind.");
  runCcPreview();
  ccPlayAnchor();
  return true;
}
function studioSyncFromRelight() {
  if (!studioFrameSyncOn() || bundle23.syncing) return;
  if (typeof relPlayer === "undefined" || !relPlayer) return;
  const job = $("rel-job").value.trim();
  if (!job) return;
  if ($("cc-job").value.trim() !== job)
    $("cc-job").value = job;
  if (ccFrame() !== relPlayer.frame) {
    $("cc-frame").value = relPlayer.frame;
    ccTransportRender();
    if (typeof ccSyncWindowOverlay === "function")
      ccSyncWindowOverlay();
    // Preview only when CC is on screen; while Relight plays,
    // grading every frame too would halve both previews.
    const active = document.querySelector(".section.active");
    if (active && active.id === "section-color")
      ccSetFrame(relPlayer.frame, { sync: false,
                                    debounce: 150 });
  }
}
function studioSyncJobFromRelight(job, info) {
  if (!studioFrameSyncOn()) return;
  if ($("cc-job").value.trim() !== job)
    $("cc-job").value = job;
  refreshCcJobInfo(job, info);
  if (typeof relPlayer !== "undefined" && relPlayer)
    $("cc-frame").value = relPlayer.frame;
  ccTransportRender();
}
function setStudioFrameSync(on, save) {
  for (const id of ["cc-sync-relight", "rel-sync-cc"]) {
    const box = $(id);
    if (box) box.checked = !!on;
  }
  if (state.settings)
    state.settings.studio_frame_sync = !!on;
  if (save)
    saveSettings({ studio_frame_sync: !!on }).catch((e) =>
      showToast("Could not save frame sync: " + e.message,
                "warning"));
  if (on && save) {
    // Align immediately to the studio on screen -- only on a
    // user toggle. applySettings runs on EVERY save, and
    // aligning there clobbered a just-opened project's frame
    // back to the Relight playhead (jsdom harness catch).
    const active = document.querySelector(".section.active");
    if (active && active.id === "section-color")
      seekRelightToFrame(ccFrame());
    else studioSyncFromRelight();
  }
}
function applyBundle23Settings(s) {
  if (!bundle23.ready || !s) return;
  if (typeof s.studio_frame_sync === "boolean")
    setStudioFrameSync(s.studio_frame_sync, false);
  renderRecentProjects();
}

// -- Drop anywhere ----------------------------------------------
// One routing table for a file dropped on any part of the app.
// Specific zones (Generate player, project panel, CC reference
// drop, chain) keep their own handlers; everywhere else used
// to navigate the window to the dropped file, losing the
// session. Internal drags (tools, layers) carry no Files and
// are never touched.
const DROP_VIDEO_EXT = /\.(mp4|mov|mkv|webm|m4v|avi)$/i;
const DROP_IMAGE_EXT = /\.(png|jpe?g|gif|webp|bmp|tiff?)$/i;
function dropRouteForFile(name, section, isDirectory) {
  const fileName = String(name || "");
  if (isDirectory) return "job";
  if (/\.amvfxproj$/i.test(fileName)) return "project";
  if (/\.cube$/i.test(fileName)) return "lut";
  if (DROP_VIDEO_EXT.test(fileName)) return "generate";
  if (DROP_IMAGE_EXT.test(fileName))
    return section === "color" ? "reference" : "generate";
  if (/\.json$/i.test(fileName)) return "ambiguous-json";
  return "unsupported";
}
function droppedFilePath(file) {
  return (window.amvfx && window.amvfx.pathForFile &&
          window.amvfx.pathForFile(file)) ||
         file.path || "";
}
function routeDroppedJobFolder(path) {
  $("rel-job").value = path;
  $("cc-job").value = path;
  ccPreviewCache.clear();
  const active = document.querySelector(".section.active");
  const stayColor = active && active.id === "section-color";
  if (!stayColor) goto("relight");
  if (typeof loadRelightSequence === "function")
    loadRelightSequence();
  ccJobChanged();
  if (stayColor) scheduleCcPreview();
  showToast("Job folder opened: " + rqJobBase(path) +
    (stayColor ? " — grading its frame; Relight follows " +
                 "the same playhead."
               : " — live relight previews it."), "success");
}
function routeDroppedClips(files) {
  // First clip becomes the Generate input; any more queue
  // behind it with the current settings (batch queue), each
  // named if it could not queue.
  goto("generate");
  const paths = files.map(droppedFilePath);
  if (!paths[0]) {
    $("gen-status").textContent =
      "Drop could not read that file's path — use Browse… " +
      "instead.";
    return;
  }
  $("gen-input").value = paths[0];
  enforceFormatForInput();
  previewChosenClip(paths[0]);
  if (files.length < 2) {
    showToast("Clip ready in Generate: " + files[0].name,
              "success");
    return;
  }
  let queued = 0;
  const failed = [];
  for (let i = 1; i < files.length; i++) {
    if (!paths[i]) { failed.push(files[i].name); continue; }
    $("gen-input").value = paths[i];
    enforceFormatForInput();
    if (addQueuedClip()) queued += 1;
    else failed.push(files[i].name);
  }
  $("gen-input").value = paths[0];
  enforceFormatForInput();
  previewChosenClip(paths[0]);
  showToast(`Dropped ${files.length} clips — first is the ` +
    `Generate input, ${queued} queued for batch` +
    (failed.length
      ? `; could not queue: ${failed.join(", ")}` : "") + ".",
    failed.length ? "warning" : "success");
}
function handleGlobalDrop(files, entries) {
  if (!files.length) return false;
  const active = document.querySelector(".section.active");
  const section = active
    ? active.id.replace("section-", "") : "";
  const routes = files.map((file, i) => dropRouteForFile(
    file.name, section,
    !!(entries[i] && entries[i].isDirectory)));
  // Several clips/images outside CC queue as a batch.
  if (files.length > 1 &&
      routes.every((r) => r === "generate")) {
    routeDroppedClips(files);
    return true;
  }
  const at = routes.findIndex((r) =>
    r !== "unsupported" && r !== "ambiguous-json");
  const ignored = files.length - 1;
  const ignoredNote = ignored > 0
    ? ` ${ignored} other file(s) ignored — drop clips ` +
      "together to batch-queue them."
    : "";
  if (at < 0) {
    const droppedName = files[0].name;
    showToast(routes[0] === "ambiguous-json"
      ? `“${droppedName}” is JSON — AMVFX will not guess whether ` +
        "it is a preset, look, settings or project file; " +
        "use that panel's Import/Open button."
      : `“${droppedName}” is not a clip, image, job folder, ` +
        ".amvfxproj or .cube LUT — nothing was opened.",
      "warning");
    return true;
  }
  const file = files[at], route = routes[at];
  if (route === "project") {
    goto("home");
    openProjectFile(file);
  } else if (route === "lut") {
    goto("color");
    ccImportLutFile(file, "");
  } else if (route === "reference") {
    importReferenceFile(file);
  } else if (route === "job") {
    const path = droppedFilePath(file);
    if (path) routeDroppedJobFolder(path);
    else showToast("Drop could not read that folder's " +
      "path — use Browse… in Relight instead.", "warning");
  } else if (route === "generate") {
    routeDroppedClips([file]);
  }
  if (ignoredNote)
    setTimeout(() => showToast(ignoredNote.trim(),
                               "warning"), 50);
  return true;
}
function initDropAnywhere() {
  const overlay = $("drop-overlay");
  const hasFiles = (e) => e.dataTransfer &&
    [...(e.dataTransfer.types || [])].includes("Files");
  const inSpecificZone = (e) => e.target && e.target.closest &&
    e.target.closest("#gen-player, #project-panel, " +
                     "#cc-reference-drop");
  const hide = () => {
    bundle23.dragDepth = 0;
    if (overlay) overlay.hidden = true;
  };
  window.addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    bundle23.dragDepth += 1;
    if (overlay && !inSpecificZone(e)) overlay.hidden = false;
  });
  window.addEventListener("dragover", (e) => {
    if (!hasFiles(e)) return;
    // Always preventDefault: an unhandled file drop navigates
    // the window to the file and the session is gone.
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    if (overlay)
      overlay.hidden = !!inSpecificZone(e);
  });
  window.addEventListener("dragleave", (e) => {
    if (!hasFiles(e)) return;
    bundle23.dragDepth = Math.max(0, bundle23.dragDepth - 1);
    if (!bundle23.dragDepth && overlay) overlay.hidden = true;
  });
  window.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    hide();
    // Specific zones already handled this drop in their own
    // listeners (they run before this window bubble handler).
    if (inSpecificZone(e)) return;
    const files = [...(e.dataTransfer.files || [])];
    const entries = [...(e.dataTransfer.items || [])].map(
      (item) => item.webkitGetAsEntry
        ? item.webkitGetAsEntry() : null);
    handleGlobalDrop(files, entries);
  });
}

// -- Recent projects --------------------------------------------
function recentProjectsNow() {
  const list = state.settings &&
    state.settings.recent_projects;
  return Array.isArray(list) ? list : [];
}
function renderRecentProjects() {
  const host = $("recent-projects-list");
  if (!host) return;
  const recents = recentProjectsNow();
  const signature = JSON.stringify(recents.map((r) =>
    [r.name, r.saved_at]));
  if (signature === bundle23.recentSignature) return;
  bundle23.recentSignature = signature;
  const clearBtn = $("recent-projects-clear");
  if (clearBtn) clearBtn.disabled = !recents.length;
  host.innerHTML = "";
  if (!recents.length) {
    host.innerHTML = "<p class='hint'>No recent projects " +
      "yet — saving or opening a project pins it here for " +
      "one-click reopen (queued renders still come back " +
      "paused).</p>";
    return;
  }
  for (const entry of recents) {
    const ws = (entry.project && entry.project.workspace) || {};
    const jobs = ws.jobs || {};
    const layers = ((ws.color || {}).stack || []).length;
    const row = document.createElement("div");
    row.className = "recent-project-row";
    row.setAttribute("role", "listitem");
    const main = document.createElement("div");
    main.className = "recent-project-main";
    const title = document.createElement("b");
    title.textContent = entry.name;
    const meta = document.createElement("span");
    meta.className = "hint";
    meta.textContent = [
      entry.saved_at ? "saved " + entry.saved_at : "",
      rqJobBase(jobs.cc_job || jobs.relight_job || ""),
      layers ? layers + " CC layer(s)" : "no CC layers",
      (ws.render_queue || []).length
        ? (ws.render_queue || []).length +
          " queued render(s), restored paused" : "",
    ].filter(Boolean).join(" · ");
    main.append(title, meta);
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = "Open";
    open.setAttribute("aria-label",
                      "Open recent project " + entry.name);
    open.addEventListener("click", () =>
      openRecentProject(entry));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "✕";
    remove.setAttribute("aria-label",
      "Remove " + entry.name + " from recent projects");
    remove.title = "Remove from recents (the .amvfxproj " +
                   "file on disk is untouched)";
    remove.addEventListener("click", () =>
      saveRecentProjects(recentProjectsNow().filter(
        (r) => r.name !== entry.name),
        `Removed “${entry.name}” from recent projects.`));
    row.append(main, open, remove);
    host.appendChild(row);
  }
}
async function saveRecentProjects(list, note) {
  if (state.settings) state.settings.recent_projects = list;
  bundle23.recentSignature = "";
  renderRecentProjects();
  try {
    await saveSettings({ recent_projects: list });
  } catch (e) {
    projectStatus("Recent projects could not be saved: " +
                  e.message);
    return false;
  }
  if (note) projectStatus(note);
  return true;
}
async function rememberRecentProject(project) {
  if (!project || !project.name) return false;
  const entry = { name: project.name,
                  saved_at: project.saved_at || "",
                  project };
  const list = [entry, ...recentProjectsNow().filter(
    (r) => r.name !== project.name)].slice(0, 8);
  const ok = await saveRecentProjects(list, "");
  // The engine caps snapshot size: if it dropped this one,
  // say so instead of leaving a row that vanishes on restart.
  if (ok && !recentProjectsNow().some(
        (r) => r.name === project.name))
    projectStatus(`“${project.name}” is too large for ` +
      "Recent projects — the .amvfxproj file still opens " +
      "normally from Open project…");
  return ok;
}
async function openRecentProject(entry) {
  if (!entry || !entry.project) return false;
  goto("home");
  projectStatus(`Opening recent project “${entry.name}”…`);
  // Re-validate through the engine: a stored snapshot is
  // never trusted raw, exactly like a file on disk.
  const r = await api("POST", "/api/project/validate",
    { project: entry.project })
    .catch((e) => ({ error: e.message }));
  if (!r || r.error || !r.project) {
    projectStatus("Open failed: " +
      ((r && r.error) || "no reply from the engine") +
      ` (recent project “${entry.name}”)`);
    showToast("Recent project open failed: " +
      ((r && r.error) || "no reply"), "error");
    return false;
  }
  const applied = await applyProject(r.project,
                                     r.warnings || []);
  if (applied) rememberRecentProject(r.project);
  return applied;
}

function initBundle23() {
  bundle23.ready = true;
  // Transport wiring.
  const wire = (id, fn) => {
    const el = $(id);
    if (el) el.addEventListener("click", fn);
  };
  wire("cc-play", ccTogglePlayback);
  wire("cc-prev-frame", (e) =>
    ccStepFrame(e.shiftKey ? -10 : -1));
  wire("cc-next-frame", (e) =>
    ccStepFrame(e.shiftKey ? 10 : 1));
  wire("cc-back10", () => ccStepFrame(-10));
  wire("cc-fwd10", () => ccStepFrame(10));
  const seek = $("cc-seek");
  if (seek) {
    seek.addEventListener("input", () => {
      ccPausePlayback("");
      ccSetFrame(Number(seek.value), { debounce: 150 });
    });
    seek.addEventListener("change", () =>
      ccSetFrame(Number(seek.value)));
  }
  const speed = $("cc-play-speed");
  if (speed) speed.addEventListener("change", () => {
    if (bundle23.ccPlaying) ccPlayAnchor();
  });
  const syncBox = $("cc-sync-relight");
  if (syncBox) syncBox.addEventListener("change", () =>
    setStudioFrameSync(syncBox.checked, true));
  // Mirror sync toggle in the Relight centre toolbar.
  const toolbar = $("rel-centre-toolbar");
  if (toolbar && !$("rel-sync-cc")) {
    const label = document.createElement("label");
    label.className = "check studio-sync-label";
    label.title = "Stepping, scrubbing or playing here " +
      "moves the Color Correction playhead to the same " +
      "frame of the same job (and vice versa)";
    label.innerHTML = "<input type=\"checkbox\" " +
      "id=\"rel-sync-cc\" checked> Sync frame with CC";
    toolbar.appendChild(label);
    $("rel-sync-cc").addEventListener("change", (e) =>
      setStudioFrameSync(e.target.checked, true));
  }
  if (state.settings &&
      typeof state.settings.studio_frame_sync === "boolean")
    setStudioFrameSync(state.settings.studio_frame_sync,
                       false);
  const clearBtn = $("recent-projects-clear");
  if (clearBtn) clearBtn.addEventListener("click", () => {
    if (!recentProjectsNow().length) return;
    if (!confirm("Clear recent projects? The .amvfxproj " +
                 "files on disk stay; only this list goes."))
      return;
    saveRecentProjects([], "Recent projects cleared.");
  });
  initDropAnywhere();
  renderRecentProjects();
  refreshCcJobInfo();
  ccTransportRender();
}
initBundle23();

// ---- Bundle 24: proxy preview quality, render work area,
// CC split two grades, Relight light gizmo --------------------
// Audit of the remaining production gaps: Relight preview was
// hard-capped 720px (480 while dragging) and CC graded every
// preview at FULL source width with no choice either way;
// renders always covered the whole job (checking a 12-frame
// move meant rendering 300 frames); CC split compared chain
// vs BEFORE only -- two candidate grades could not sit side
// by side; and light azimuth/elevation were flat sliders +
// a 2D handle map where front/back (the thing that decides
// rim vs key) was invisible. All four are preview/render
// scope only: renders stay full-resolution, the work area
// keeps original frame numbers, grade B never touches the
// chain, and the gizmo drives the same light objects.

// -- Proxy preview quality -------------------------------------
const PREVIEW_QUALITY_WIDTHS = { proxy: 480, balanced: 960,
                                 full: 0 };
function previewQuality() {
  const q = state.settings &&
    state.settings.preview_quality;
  return PREVIEW_QUALITY_WIDTHS[q] !== undefined
    ? q : "balanced";
}
function previewWidthFor(dragging) {
  // While dragging a light the preview caps lower so the
  // handle keeps up; release re-renders at the chosen width
  // (the existing pointerup liveRelight). Full while
  // dragging would shade 4K per pointermove.
  const q = previewQuality();
  if (!dragging) return PREVIEW_QUALITY_WIDTHS[q];
  return q === "full" ? 720 : 480;
}
function syncPreviewQualitySelects() {
  for (const id of ["rel-preview-quality",
                    "cc-preview-quality"]) {
    const el = $(id);
    if (el) el.value = previewQuality();
  }
}
function rerenderStudioPreviews() {
  ccPreviewCache.clear();
  bundle24.gradeBKey = "";  // B re-renders at the new width
  if ($("rel-job").value.trim() && $("rel-live").checked)
    liveRelight();
  if (ccJob() && (ccStack.length || $("cc-after").src))
    runCcPreview();
}
function setPreviewQuality(quality, save) {
  if (PREVIEW_QUALITY_WIDTHS[quality] === undefined)
    quality = "balanced";
  const changed = quality !== previewQuality();
  if (state.settings)
    state.settings.preview_quality = quality;
  syncPreviewQualitySelects();
  if (!changed) return quality;
  if (save)
    saveSettings({ preview_quality: quality }).catch((e) =>
      showToast("Could not save preview quality: " +
                e.message, "warning"));
  rerenderStudioPreviews();
  const note = quality === "full"
    ? "Preview quality: Full — previews render at source " +
      "width (renders were always full-resolution)."
    : `Preview quality: ${quality} ` +
      `(${PREVIEW_QUALITY_WIDTHS[quality]}px) — faster ` +
      "previews, renders stay full-resolution.";
  if ($("rel-job").value.trim())
    $("rel-status").textContent = note;
  if (ccJob()) ccStatus(note);
  return quality;
}
function cyclePreviewQuality() {
  const order = ["proxy", "balanced", "full"];
  const next = order[(order.indexOf(previewQuality()) + 1) %
                     order.length];
  goto(document.querySelector(".section.active") &&
       document.querySelector(".section.active").id ===
       "section-color" ? "color" : "relight");
  return setPreviewQuality(next, true);
}
function applyBundle24Settings(s, forceQuality) {
  if (!bundle24.ready || !s) return;
  // Only a forced apply (first load / import / the patch that
  // set it) may move the selects, and only an actual change
  // re-renders -- applySettings runs on every save, and
  // re-rendering both previews per unrelated save would
  // fight the user (bundle 23 harness lesson).
  if (forceQuality &&
      PREVIEW_QUALITY_WIDTHS[s.preview_quality] !== undefined &&
      s.preview_quality !== previewQuality()) {
    if (state.settings)
      state.settings.preview_quality = s.preview_quality;
    syncPreviewQualitySelects();
    rerenderStudioPreviews();
  } else syncPreviewQualitySelects();
  syncWorkAreaUi();
}

// -- Render work area ------------------------------------------
function workAreaJobFor(studio) {
  return (studio === "cc" ? ccJob()
          : $("rel-job").value.trim());
}
function workAreaFrameFor(studio) {
  if (studio === "cc") return ccFrame();
  return (typeof relPlayer !== "undefined" && relPlayer)
    ? relPlayer.frame : 0;
}
function workAreaPayload(job) {
  const wa = bundle24.workArea;
  if (!wa.use || !job || wa.job !== job) return null;
  return { start: wa.start, end: wa.end };
}
function workAreaNote(studio) {
  const wa = bundle24.workArea;
  const job = workAreaJobFor(studio);
  if (!wa.use)
    return "Whole job renders — I/O sets a range.";
  if (!job)
    return `Work area frames ${wa.start + 1}–${wa.end + 1} ` +
      "set — pick a job folder to render it.";
  if (wa.job !== job)
    return `Work area frames ${wa.start + 1}–${wa.end + 1} ` +
      `belong to ${rqJobBase(wa.job)} — this job renders ` +
      "whole until you set in/out here.";
  const count = studio === "cc" ? ccKnownCount() : 0;
  return `Rendering frames ${wa.start + 1}–${wa.end + 1}` +
    (count ? ` of ${count}` : "") +
    " only (sequence names keep original numbers; " +
    "video audio trims to match).";
}
function syncWorkAreaUi() {
  const wa = bundle24.workArea;
  for (const studio of ["rel", "cc"]) {
    const use = $(studio + "-wa-use");
    if (!use) continue;
    use.checked = wa.use;
    for (const [id, value] of [
        [studio + "-wa-in", wa.start + 1],
        [studio + "-wa-out", wa.end + 1]]) {
      const el = $(id);
      if (el && document.activeElement !== el)
        el.value = value;
    }
    const note = $(studio + "-wa-note");
    if (note) note.textContent = workAreaNote(studio);
  }
}
function setWorkAreaPoint(studio, which, frame) {
  const wa = bundle24.workArea;
  const job = workAreaJobFor(studio);
  let n = Math.max(0, Math.floor(Number(frame) || 0));
  const count = studio === "cc" ? ccKnownCount() : 0;
  if (count) n = Math.min(n, count - 1);
  if (wa.job !== job) {
    // A range from another job must not silently apply here:
    // first point set in this job starts a fresh range.
    wa.job = job; wa.start = n; wa.end = n;
  }
  if (which === "in") {
    wa.start = n;
    if (wa.end < wa.start) wa.end = wa.start;
  } else {
    wa.end = n;
    if (wa.start > wa.end) wa.start = wa.end;
  }
  wa.use = true;
  syncWorkAreaUi();
  const msg = `Work area ${which} set at frame ${n + 1} — ` +
    workAreaNote(studio);
  if (studio === "cc") ccStatus(msg);
  else $("rel-status").textContent = msg;
  return { start: wa.start, end: wa.end };
}
function setWorkAreaAtPlayhead(which) {
  const active = document.querySelector(".section.active");
  const studio = active && active.id === "section-color"
    ? "cc" : "rel";
  if (studio === "rel" &&
      !(active && active.id === "section-relight"))
    goto("relight");
  return setWorkAreaPoint(studio, which,
                          workAreaFrameFor(studio));
}
function clearWorkArea() {
  bundle24.workArea = { job: "", use: false, start: 0,
                        end: 0 };
  syncWorkAreaUi();
  const msg = "Work area cleared — renders cover the " +
    "whole job again.";
  const active = document.querySelector(".section.active");
  if (active && active.id === "section-color")
    ccStatus(msg);
  else if ($("rel-status"))
    $("rel-status").textContent = msg;
}

// -- CC split two grades ---------------------------------------
function ccSetGradeB(snap) {
  if (!snap || !snap.stack) return false;
  bundle24.gradeB = { name: snap.name,
                      stack: ccClone(snap.stack), snap };
  bundle24.gradeBKey = "";
  $("cc-compare").value = "grades";
  ccApplyCompare();
  ccStatus(`Split two grades — A: live chain (left), ` +
    `B: ${snap.name} (right), same frame. Drag Split to ` +
    "move the divide; Swap A/B flips them.");
  // A renders (or paints from cache), then B renders beside
  // it via the runCcPreview hook; with no A yet B still
  // renders so the right side is never a stale frame.
  if (ccJob()) runCcPreview();
  ccRenderGradeB();
  return true;
}
function ccClearGradeB(say) {
  bundle24.gradeB = null;
  bundle24.gradeBKey = "";
  const img = $("cc-grade-b");
  if (img) { img.hidden = true; img.removeAttribute("src"); }
  if ($("cc-compare").value === "grades")
    $("cc-compare").value = "after";
  ccApplyCompare();
  if (say !== false)
    ccStatus("Grade B cleared — comparing against Before " +
             "again.");
}
async function ccRenderGradeB() {
  const gradeB = bundle24.gradeB;
  if (!gradeB || $("cc-compare").value !== "grades")
    return false;
  const job = ccJob();
  if (!job) return false;
  const key = ccPreviewKey(job, ccFrame(), gradeB.stack,
                           previewQuality());
  if (key === bundle24.gradeBKey && $("cc-grade-b").src) {
    ccApplyCompare();
    return true;
  }
  if (bundle24.gradeBInFlight) {
    bundle24.gradeBQueued = true;
    return false;
  }
  bundle24.gradeBInFlight = true;
  let r;
  try {
    r = await api("POST", "/api/effects/apply", {
      job_dir: job, frame: ccFrame(),
      stack: ccClone(gradeB.stack),
      preview_width: previewWidthFor(false),
    }).catch((e) => ({ error: e.message }));
  } finally {
    bundle24.gradeBInFlight = false;
  }
  const queued = bundle24.gradeBQueued;
  bundle24.gradeBQueued = false;
  if (!r || r.error || !r.path) {
    ccStatus("Grade B render failed: " +
      ((r && r.error) || "no preview returned") +
      " — grade A is untouched.");
    return false;
  }
  // The user may have cleared/swapped B while it rendered.
  if (bundle24.gradeB !== gradeB) return false;
  bundle24.gradeBKey = key;
  $("cc-grade-b").src =
    (await fileUrl(r.path)) + "&t=" + Date.now();
  ccApplyCompare();
  if (queued) ccRenderGradeB();
  return true;
}
function ccSwapGrades() {
  const gradeB = bundle24.gradeB;
  if (!gradeB) {
    ccStatus("No grade B to swap — Split a snapshot first.");
    return false;
  }
  const oldA = { name: "Previous chain",
                 stack: ccSerializeStack(), snap: null };
  bundle24.gradeB = oldA;
  bundle24.gradeBKey = "";
  const applied = ccApplyStackEntries(
    ccClone(gradeB.stack), `grade B (${gradeB.name})`, false);
  if (applied === false) {
    bundle24.gradeB = gradeB;  // locked-chain confirm said no
    bundle24.gradeBKey = "";
    ccRenderGradeB();
    return false;
  }
  $("cc-compare").value = "grades";
  ccApplyCompare();
  ccStatus(`Swapped — A is now ${gradeB.name}, B is the ` +
    "previous chain (undo restores the chain; B keeps " +
    "the old grade).");
  return true;
}

// -- Relight light gizmo (3D-ish orbit pad) --------------------
// Engine convention: azimuth 0 front (camera side), 90
// right, 180 back, 270 left; elevation up. Projection is
// orthographic: x right, y up, depth toward camera --
// behind-character lights (depth < 0) draw hollow so rim/
// back lights read as behind at a glance.
function lightGizmoProject(azimuth, elevation) {
  const az = azimuth * Math.PI / 180;
  const el = elevation * Math.PI / 180;
  return { x: Math.sin(az) * Math.cos(el),
           y: -Math.sin(el),
           depth: Math.cos(az) * Math.cos(el) };
}
function gizmoLightAngles(light) {
  // Key follows its sliders (the drag-the-sun source of
  // truth); other lights carry their own angles.
  if (light.name === "key" && $("rel-az") && $("rel-el"))
    return { azimuth: Number($("rel-az").value),
             elevation: Number($("rel-el").value) };
  return { azimuth: light.azimuth,
           elevation: light.elevation };
}
function gizmoPlace(light) {
  const angles = gizmoLightAngles(light);
  const p = lightGizmoProject(angles.azimuth,
                              angles.elevation);
  // Distance pulls the dot outward from the character:
  // near lights sit close to the centre figure, far ones
  // toward the pad edge (clamped so it never leaves).
  const reach = 0.45 + Math.min(1,
    Math.max(0, (Number(light.distance) - 0.2) / 5.8)) * 0.5;
  return { ...p, ...angles,
           fx: 0.5 + p.x * 0.42 * reach / 0.95,
           fy: 0.52 + p.y * 0.40 * reach / 0.95 };
}
function drawLightGizmo() {
  const canvas = $("rel-light-gizmo");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  if (!ctx || !ctx.clearRect) return;
  const W = canvas.width, H = canvas.height;
  const cx = W / 2, cy = H * 0.52;
  ctx.clearRect(0, 0, W, H);
  ctx.save();
  // Horizon ellipse + orbit rings (front solid, back dashed).
  ctx.strokeStyle = "rgba(255,255,255,0.28)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.ellipse(cx, cy, W * 0.42, H * 0.16, 0, 0, Math.PI);
  ctx.stroke();
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.ellipse(cx, cy, W * 0.42, H * 0.16, 0, Math.PI,
              Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.ellipse(cx, cy, W * 0.42, H * 0.40, 0, 0, Math.PI * 2);
  ctx.strokeStyle = "rgba(255,255,255,0.14)";
  ctx.stroke();
  // Character marker at the centre.
  ctx.fillStyle = "rgba(255,255,255,0.85)";
  ctx.beginPath();
  ctx.arc(cx, cy - 10, 5, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillRect(cx - 2, cy - 5, 4, 16);
  ctx.font = "10px system-ui, sans-serif";
  ctx.fillStyle = "rgba(255,255,255,0.65)";
  ctx.textAlign = "center";
  ctx.fillText("back 180°", cx, 12);
  ctx.fillText("front 0° (camera)", cx, H - 4);
  ctx.textAlign = "left";
  ctx.fillText("left 270°", 4, cy + 3);
  ctx.textAlign = "right";
  ctx.fillText("right 90°", W - 4, cy + 3);
  const lights = ensureRelightLights();
  // Behind lights first so front lights paint over them.
  const placed = lights.map((light) =>
    ({ light, pos: gizmoPlace(light) }))
    .sort((a, b) => a.pos.depth - b.pos.depth);
  for (const { light, pos } of placed) {
    const x = pos.fx * W, y = pos.fy * H;
    const selected = light.name === relightSelectedLight;
    const r = selected ? 10 : 7;
    ctx.save();
    ctx.globalAlpha = light.enabled ? 1 : 0.35;
    ctx.strokeStyle = "rgba(255,255,255,0.35)";
    ctx.setLineDash(pos.depth < 0 ? [3, 3] : []);
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(x, y);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    if (pos.depth < 0) {
      ctx.strokeStyle = light.color;
      ctx.lineWidth = 2;
      ctx.stroke();
    } else {
      ctx.fillStyle = light.color;
      ctx.fill();
    }
    if (selected) {
      ctx.beginPath();
      ctx.arc(x, y, r + 4, 0, Math.PI * 2);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    ctx.fillStyle = "rgba(255,255,255,0.9)";
    ctx.textAlign = "center";
    ctx.fillText(light.enabled ? light.name
                               : light.name + " off",
                 x, y - r - 5);
    ctx.restore();
  }
  ctx.restore();
  const light = selectedLight();
  const angles = gizmoLightAngles(light);
  const depth = lightGizmoProject(angles.azimuth,
                                  angles.elevation).depth;
  const where = depth > 0.25 ? "in front of the character"
    : depth < -0.25 ? "behind the character"
    : "beside the character";
  const readout = $("rel-light-gizmo-readout");
  if (readout) readout.textContent =
    `${light.name}: azimuth ${Math.round(angles.azimuth)}°, ` +
    `elevation ${Math.round(angles.elevation)}°, ` +
    `distance ${Number(light.distance).toFixed(2)} — ` +
    where + (light.enabled ? "." : " (disabled).");
  canvas.setAttribute("aria-valuetext",
    `${light.name} light azimuth ` +
    `${Math.round(angles.azimuth)} degrees, elevation ` +
    `${Math.round(angles.elevation)} degrees, ${where}`);
}
function gizmoMoveSelected(dAz, dEl, dDistance) {
  const light = selectedLight();
  const angles = gizmoLightAngles(light);
  if (dDistance) {
    const next = Math.max(0.2, Math.min(6,
      Number(light.distance) + dDistance));
    if (next !== Number(light.distance))
      lightEditorChanged("distance",
                         Math.round(next * 100) / 100);
    return;
  }
  const az = ((Math.round(angles.azimuth + dAz) % 360) +
              360) % 360;
  const el = Math.max(-60, Math.min(90,
    Math.round(angles.elevation + dEl)));
  // Both fields through lightEditorChanged so sliders,
  // handles, undo history and live preview stay in sync.
  lightEditorChanged("azimuth", az);
  lightEditorChanged("elevation", el);
}
function initLightGizmo() {
  const canvas = $("rel-light-gizmo");
  if (!canvas || canvas.dataset.gizmoWired) return;
  canvas.dataset.gizmoWired = "1";
  canvas.addEventListener("pointerdown", (e) => {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    // Clicking a dot selects that light first.
    const fx = (e.clientX - rect.left) / rect.width;
    const fy = (e.clientY - rect.top) / rect.height;
    let best = null, bestDist = 0.09;
    for (const light of ensureRelightLights()) {
      const pos = gizmoPlace(light);
      const dist = Math.hypot(pos.fx - fx, pos.fy - fy);
      if (dist < bestDist) { best = light; bestDist = dist; }
    }
    if (best && best.name !== relightSelectedLight)
      selectLight(best.name, false);
    canvas.setPointerCapture(e.pointerId);
    relLightDragging = true;
    bundle24.gizmoDrag = { x: e.clientX, y: e.clientY };
    canvas.focus();
  });
  canvas.addEventListener("pointermove", (e) => {
    const drag = bundle24.gizmoDrag;
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!dx && !dy) return;
    drag.x = e.clientX; drag.y = e.clientY;
    if (e.shiftKey) gizmoMoveSelected(0, 0, dy * 0.02);
    else gizmoMoveSelected(dx * 0.6, -dy * 0.6, 0);
  });
  for (const ev of ["pointerup", "pointercancel"])
    canvas.addEventListener(ev, () => {
      if (!bundle24.gizmoDrag) return;
      bundle24.gizmoDrag = null;
      relLightDragging = false;
      liveRelight();  // chosen preview width on release
    });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    gizmoMoveSelected(0, 0, (e.deltaY > 0 ? 1 : -1) * 0.1);
  }, { passive: false });
  canvas.addEventListener("dblclick", () => {
    const light = selectedLight();
    lightEditorChanged("azimuth", 0);
    lightEditorChanged("elevation", 45);
    $("rel-status").textContent =
      `${light.name} light reset to front-top ` +
      "(azimuth 0°, elevation 45°) on the orbit pad.";
  });
  canvas.addEventListener("keydown", (e) => {
    const step = e.shiftKey ? 15 : 5;
    if (e.key === "ArrowLeft") gizmoMoveSelected(-step, 0, 0);
    else if (e.key === "ArrowRight")
      gizmoMoveSelected(step, 0, 0);
    else if (e.key === "ArrowUp") gizmoMoveSelected(0, step, 0);
    else if (e.key === "ArrowDown")
      gizmoMoveSelected(0, -step, 0);
    else if (e.key === "+" || e.key === "=")
      gizmoMoveSelected(0, 0, -0.1);
    else if (e.key === "-" || e.key === "_")
      gizmoMoveSelected(0, 0, 0.1);
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  drawLightGizmo();
}

// -- Bundle 24 wiring ------------------------------------------
function initBundle24() {
  bundle24.ready = true;
  syncPreviewQualitySelects();
  for (const id of ["rel-preview-quality",
                    "cc-preview-quality"]) {
    const el = $(id);
    if (el) el.addEventListener("change", () =>
      setPreviewQuality(el.value, true));
  }
  for (const studio of ["rel", "cc"]) {
    const wire = (suffix, fn) => {
      const el = $(studio + suffix);
      if (el) el.addEventListener("click", fn);
    };
    wire("-wa-set-in", () => setWorkAreaPoint(
      studio, "in", workAreaFrameFor(studio)));
    wire("-wa-set-out", () => setWorkAreaPoint(
      studio, "out", workAreaFrameFor(studio)));
    wire("-wa-clear", clearWorkArea);
    const use = $(studio + "-wa-use");
    if (use) use.addEventListener("change", () => {
      const wa = bundle24.workArea;
      wa.use = use.checked;
      if (wa.use && wa.job !== workAreaJobFor(studio)) {
        // Ticking the box in this studio adopts the range
        // for this job (named in the note), it does not
        // silently keep rendering another job's range.
        wa.job = workAreaJobFor(studio);
        if (wa.end < wa.start) wa.end = wa.start;
      }
      syncWorkAreaUi();
    });
    for (const which of ["in", "out"]) {
      const el = $(studio + "-wa-" + which);
      if (el) el.addEventListener("change", () => {
        const frame = Math.max(1,
          Math.floor(Number(el.value) || 1)) - 1;
        setWorkAreaPoint(studio, which, frame);
      });
    }
  }
  const swap = $("cc-grade-swap");
  if (swap) swap.addEventListener("click", ccSwapGrades);
  const clearB = $("cc-grade-clear");
  if (clearB) clearB.addEventListener("click", () =>
    ccClearGradeB(true));
  const compare = $("cc-compare");
  if (compare) compare.addEventListener("change", () => {
    if (compare.value === "grades") {
      if (bundle24.gradeB) ccRenderGradeB();
      else ccStatus("Split two grades — take a Snapshot, " +
        "then its Split button puts it on the right (B) " +
        "against the live chain (A).");
    }
  });
  // I / O work-area keys in the two studios (typing and
  // modifier chords untouched; palette/help modal guard).
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.repeat)
      return;
    if (e.key !== "i" && e.key !== "I" &&
        e.key !== "o" && e.key !== "O") return;
    const tag = (e.target && e.target.tagName) || "";
    if (/INPUT|TEXTAREA|SELECT/.test(tag) ||
        (e.target && e.target.isContentEditable)) return;
    const palette = $("palette-overlay");
    const help = $("shortcuts-overlay");
    if ((palette && !palette.hidden) ||
        (help && !help.hidden)) return;
    const active = document.querySelector(".section.active");
    const studio = active && active.id === "section-color"
      ? "cc" : active && active.id === "section-relight"
      ? "rel" : "";
    if (!studio) return;
    e.preventDefault();
    setWorkAreaPoint(studio,
      (e.key === "i" || e.key === "I") ? "in" : "out",
      workAreaFrameFor(studio));
  });
  initLightGizmo();
  syncWorkAreaUi();
  if (state.settings &&
      PREVIEW_QUALITY_WIDTHS[
        state.settings.preview_quality] !== undefined)
    syncPreviewQualitySelects();
}
initBundle24();

// ---- Phase 0+1 shell: shared job context + Timeline workspace --
// One job folder for every WORK studio. The context bar mirrors
// Relight's job field (the field every studio already reads) and
// Color Correction's; editing any one updates the others, so
// switching studios never re-asks which job this is.
function syncJobContext(source) {
  const ctx = $("ctx-job"); if (!ctx) return;
  const rel = $("rel-job"), cc = $("cc-job");
  const value = (source && source.value) ||
    (rel && rel.value) || (cc && cc.value) || "";
  for (const el of [ctx, rel, cc])
    if (el && el !== source && el.value !== value)
      el.value = value;
  const passes = $("ctx-passes");
  if (passes) {
    const known = (typeof relightKnownPasses !== "undefined" &&
      relightKnownPasses) ? [...relightKnownPasses] : [];
    passes.textContent = !value ? ""
      : known.length ? "passes: " + known.join(" · ")
      : "job set — passes load in Relight";
    passes.title = value;
  }
}
function enterTimelineWorkspace() {
  if (typeof renderTimeline === "function") renderTimeline();
  if (typeof syncTimelinePlayhead === "function")
    syncTimelinePlayhead();
  syncTimelinePreview();
}
function syncTimelinePreview(current, total) {
  const img = $("tl-preview"), empty = $("tl-preview-empty");
  if (!img) return;
  const frame = $("rel-frame"), overlay = $("rel-overlay");
  const src = (overlay && !overlay.hidden && overlay.src) ||
    (frame && frame.src) || "";
  if (src && img.src !== src) img.src = src;
  img.hidden = !src;
  if (empty) empty.hidden = !!src;
  const readout = $("tl-frame-readout");
  if (readout && total)
    readout.textContent = `frame ${current + 1}/${total}`;
  const note = $("tl-inspector-note");
  const layer = (typeof timelineLayer === "function" &&
    typeof relTimelineSelected !== "undefined")
    ? timelineLayer(relTimelineSelected) : null;
  if (note && layer)
    note.textContent = "Selected: " + (layer.name || layer.kind) +
      " (" + layer.kind + ", blend " + (layer.blend || "normal") +
      ") — blend, opacity keyframes, trim and transitions edit " +
      "in the inspector row under the lanes.";
}
(function wireShell() {
  const ctx = $("ctx-job");
  if (ctx) {
    ctx.addEventListener("change", () => {
      syncJobContext(ctx);
      const rel = $("rel-job");
      if (rel) rel.dispatchEvent(new Event("change",
        { bubbles: true }));
    });
    const pick = $("ctx-pick");
    if (pick) pick.addEventListener("click", () => {
      const relPick = $("rel-pick");
      if (relPick) relPick.click();
    });
    for (const id of ["rel-job", "cc-job"]) {
      const el = $(id);
      if (el) el.addEventListener("change",
        () => syncJobContext(el));
    }
  }
  const play = $("tl-play");
  if (play) play.addEventListener("click",
    () => relPlayer.toggle());
  const prev = $("tl-prev"), next = $("tl-next");
  if (prev) prev.addEventListener("click",
    (e) => relPlayer.step(e.shiftKey ? -10 : -1));
  if (next) next.addEventListener("click",
    (e) => relPlayer.step(e.shiftKey ? 10 : 1));
  const host = $("tl-editor-host");
  if (host) host.addEventListener("click",
    () => setTimeout(syncTimelinePreview, 0));
  document.addEventListener("keydown", (e) => {
    if (document.body.dataset.section !== "timeline") return;
    if (/INPUT|TEXTAREA|SELECT/.test(
        (e.target && e.target.tagName) || "")) return;
    if (e.key === " ") { e.preventDefault(); relPlayer.toggle(); }
    else if (e.key === "ArrowLeft") {
      e.preventDefault(); relPlayer.step(e.shiftKey ? -10 : -1); }
    else if (e.key === "ArrowRight") {
      e.preventDefault(); relPlayer.step(e.shiftKey ? 10 : 1); }
  });
  document.body.dataset.section =
    document.body.dataset.section || "home";
  syncJobContext();
})();

// ---- UI redesign Phase 3 (v0.297.0): CC polish + Stage shell ----
// Same MBL grammar as Relight: browser left, preview centre,
// one inspector deck right, chain bottom, flat panels. Existing
// nodes are moved, never rebuilt, so every id/listener/engine
// binding (CC effects, Stage alpha/shadow/XYZ/multi) survives.
function selectCcDeck(name) {
  const tools = document.querySelector(".cc-tools");
  const insp = document.querySelector(".cc-inspector-wrap");
  if (!tools || !insp) return;
  tools.hidden = name !== "tools";
  insp.hidden = name !== "inspector";
  document.querySelectorAll("[data-cc-deck]").forEach((b) =>
    b.setAttribute("aria-pressed",
      String(b.dataset.ccDeck === name)));
}
function buildCcPhase3() {
  const head = document.querySelector(".cc-head");
  if (!head || head.dataset.phase3) return;
  head.dataset.phase3 = "1";
  head.classList.add("studio-head");
  // Header: job + frame + primary Render/Export + Queue stay
  // visible; stack/LUT/preview move to one overflow deck.
  const overflow = document.createElement("details");
  overflow.className = "cc-overflow";
  overflow.innerHTML = "<summary>More</summary>";
  const menu = document.createElement("div");
  menu.className = "cc-overflow-menu";
  for (const id of ["cc-load-stack", "cc-save-stack",
                    "cc-preview-btn", "cc-lut-import",
                    "cc-lut-export"]) {
    const el = $(id); if (el) menu.appendChild(el);
  }
  const lutSize = document.querySelector(".cc-lut-size-label");
  if (lutSize) menu.appendChild(lutSize);
  overflow.appendChild(menu);
  const primary = $("cc-export");
  if (primary) head.insertBefore(overflow, primary);
  // Right rail: Tools XOR Inspector, one deck at a time.
  const right = document.querySelector(".cc-right");
  if (right && !right.querySelector(".cc-deck-tabs")) {
    const tabs = document.createElement("div");
    tabs.className = "cc-deck-tabs studio-deck-tabs";
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", "Tools or inspector");
    for (const [deck, label] of [["tools", "Tools"],
                                 ["inspector", "Inspector"]]) {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = label;
      b.dataset.ccDeck = deck;
      b.setAttribute("aria-pressed",
        String(deck === "tools"));
      b.addEventListener("click", () => selectCcDeck(deck));
      tabs.appendChild(b);
    }
    right.insertBefore(tabs, right.firstChild);
    selectCcDeck("tools");
  }
  // Selecting a chain card / adding a tool swaps to Inspector,
  // exactly like clicking a Relight rig card.
  const chain = $("cc-chain");
  if (chain) chain.addEventListener("click", (e) => {
    if (e.target.closest(".cc-layer,.cc-node"))
      selectCcDeck("inspector");
  });
  const grid = $("cc-tool-grid");
  if (grid) {
    grid.addEventListener("click", (e) => {
      if (e.target.closest(".cc-tool"))
        selectCcDeck("inspector");
    });
    // Tools categories: one open at a time (search keeps all).
    grid.addEventListener("toggle", (e) => {
      const group = e.target;
      if (!group.classList ||
          !group.classList.contains("cc-tool-group") ||
          !group.open || ($("cc-tool-search").value || ""))
        return;
      grid.querySelectorAll(".cc-tool-group").forEach((g) => {
        if (g !== group) g.open = false;
      });
    }, true);
  }
  // Bypass-all reports its state like Relight's hold-before.
  const bypass = $("cc-bypass-all");
  if (bypass) {
    bypass.setAttribute("aria-pressed", "false");
    bypass.addEventListener("click", () => {
      const anyOn = typeof ccStack !== "undefined" &&
        ccStack.some((l) => l.enabled && !l.locked);
      bypass.setAttribute("aria-pressed", String(!anyOn));
    });
  }
  const hold = $("cc-hold-before");
  if (hold) hold.classList.add("studio-hold-before");
}
let stagePrevShadow = "0.55", stagePrevLook = "";
function stageChainState() {
  const shadowEl = $("stage-shadow-opacity");
  const shadow = shadowEl.value === "" ? NaN
    : parseFloat(shadowEl.value);
  const look = $("stage-look").value;
  const scale = $("stage-scale").value;
  return { shadow, look, scale };
}
function syncStageChain() {
  const host = $("stage-chain-strip");
  if (!host) return;
  const s = stageChainState();
  const set = (card, bypassed, amount, meta) => {
    const el = host.querySelector(`[data-stage-card="${card}"]`);
    if (!el) return;
    el.classList.toggle("bypassed", !!bypassed);
    const eye = el.querySelector(".stage-chain-bypass");
    if (eye && !eye.disabled)
      eye.setAttribute("aria-pressed", String(!bypassed));
    const amt = el.querySelector(".stage-chain-amount input");
    if (amt && document.activeElement !== amt && amount != null)
      amt.value = amount;
    const m = el.querySelector(".rig-card-meta");
    if (m && meta != null) m.textContent = meta;
  };
  set("character", false,
      s.scale === "" ? null : Number(s.scale),
      s.scale === "" ? "auto scale · alpha 1024 upgrade"
                     : `scale ${s.scale}`);
  set("plate", false, null,
      $("stage-plate").value ? "plate set" : "no plate picked");
  set("shadow", s.shadow === 0, s.shadow,
      s.shadow === 0 ? "bypassed (opacity 0)"
                     : `opacity ${s.shadow} · contact + floor cast`);
  set("grade", !s.look, null,
      s.look ? s.look : "no finish look");
  const hold = $("stage-hold-before");
  if (hold) {
    hold.disabled = !stageCompareReady;
    hold.title = stageCompareReady
      ? "Hold to see the plate before staging"
      : "Composite first — hold-before needs a result";
  }
}
function selectStageCard(name) {
  document.querySelectorAll("[data-stage-card]").forEach((c) =>
    c.classList.toggle("selected",
      c.dataset.stageCard === name));
  const group = { character: "placement", plate: null,
                  shadow: "shadow", grade: "grade" }[name];
  if (name === "plate" || name === "character")
    selectStageDeck("sources");
  document.querySelectorAll("[data-stage-group]").forEach((g) => {
    if (group) g.open = g.dataset.stageGroup === group;
  });
}
function selectStageDeck(name) {
  document.querySelectorAll("[data-stage-deck]").forEach((b) =>
    b.setAttribute("aria-pressed",
      String(b.dataset.stageDeck === name)));
  const src = $("stage-deck-sources"), looks = $("stage-deck-looks");
  if (src) src.hidden = name !== "sources";
  if (looks) looks.hidden = name !== "looks";
}
function drawStageScopes() {
  const canvas = $("stage-scopes"), img = $("stage-img");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const W = canvas.width, H = canvas.height;
  ctx.fillStyle = "#101018"; ctx.fillRect(0, 0, W, H);
  if (!img || img.hidden || !img.naturalWidth) {
    ctx.fillStyle = "#8a8a9a"; ctx.font = "12px sans-serif";
    ctx.fillText("Composite to see scopes", 12, H / 2);
    return;
  }
  try {
    const off = document.createElement("canvas");
    off.width = 160; off.height = 90;
    const octx = off.getContext("2d");
    octx.drawImage(img, 0, 0, 160, 90);
    const data = octx.getImageData(0, 0, 160, 90).data;
    const mode = ($("stage-scope-mode") || {}).value || "histogram";
    ctx.strokeStyle = "#ffffff33";
    ctx.strokeRect(0.5, 0.5, W - 1, H - 1);
    if (mode === "waveform") {
      ctx.fillStyle = "#7ee2a8";
      for (let y = 0; y < 90; y++) for (let x = 0; x < 160; x++) {
        const i = (y * 160 + x) * 4;
        const luma = (data[i] + data[i + 1] + data[i + 2]) / 765;
        ctx.fillRect(x / 160 * W, H - luma * H, 2, 2);
      }
    } else {
      const bins = new Array(64).fill(0);
      for (let i = 0; i < data.length; i += 4) {
        const luma = (data[i] + data[i + 1] + data[i + 2]) / 3;
        bins[Math.min(63, Math.floor(luma / 4))]++;
      }
      const peak = Math.max(...bins, 1);
      ctx.fillStyle = "#7ee2a8";
      bins.forEach((n, i) => {
        const h = n / peak * (H - 8);
        ctx.fillRect(i / 64 * W, H - h, W / 64 - 1, h);
      });
    }
  } catch (e) { /* tainted/undecoded frame: dock stays honest */ }
}
function buildStageShell() {
  const section = $("section-stage");
  if (!section || section.querySelector(".stage-studio")) return;
  const panels = section.querySelectorAll(":scope > .panel");
  const main = panels[0], ccCard = panels[1], looksPanel = panels[2];
  if (!main) return;
  const studio = document.createElement("div");
  studio.className = "stage-studio";
  const head = document.createElement("header");
  head.className = "stage-head studio-head";
  const title = section.querySelector("h2");
  if (title) head.appendChild(title);
  const hint = main.querySelector(".hint");
  if (hint) head.appendChild(hint);
  for (const id of ["stage-run", "stage-save", "stage-reset"]) {
    const el = $(id); if (el) head.appendChild(el);
  }
  if (ccCard) {
    const open = ccCard.querySelector(".cc-open");
    if (open) head.appendChild(open);
  }
  const grid = document.createElement("div");
  grid.className = "stage-grid";
  // Left browser rail: Sources XOR Looks, one deck at a time.
  const left = document.createElement("aside");
  left.className = "stage-browser";
  left.setAttribute("aria-label", "Stage browser");
  const tabs = document.createElement("div");
  tabs.className = "studio-deck-tabs";
  tabs.setAttribute("role", "group");
  tabs.setAttribute("aria-label", "Sources or looks");
  for (const [deck, label] of [["sources", "Sources"],
                               ["looks", "Looks"]]) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = label;
    b.dataset.stageDeck = deck;
    b.setAttribute("aria-pressed", String(deck === "sources"));
    b.addEventListener("click", () => selectStageDeck(deck));
    tabs.appendChild(b);
  }
  left.appendChild(tabs);
  const sources = document.createElement("div");
  sources.id = "stage-deck-sources";
  sources.className = "stage-deck";
  const charLabel = main.querySelector('label[for="stage-char"]');
  const plateLabel = main.querySelector('label[for="stage-plate"]');
  const rowOf = (id) => $(id) && $(id).closest(".row");
  for (const el of [charLabel, rowOf("stage-char"), plateLabel,
                    rowOf("stage-plate"),
                    main.querySelector(".stage-picker-previews"),
                    rowOf("stage-frame"),
                    main.querySelector(".stage-extras-head"),
                    $("stage-extras")])
    if (el) sources.appendChild(el);
  left.appendChild(sources);
  const looksDeck = document.createElement("div");
  looksDeck.id = "stage-deck-looks";
  looksDeck.className = "stage-deck";
  looksDeck.hidden = true;
  if (looksPanel)
    while (looksPanel.firstChild)
      looksDeck.appendChild(looksPanel.firstChild);
  left.appendChild(looksDeck);
  // Centre: compare preview dominant + hold-before + scopes.
  const centre = document.createElement("div");
  centre.className = "stage-centre";
  const toolbar = document.createElement("div");
  toolbar.className = "stage-toolbar";
  const compareBar = main.querySelector(".stage-compare-bar");
  if (compareBar) toolbar.appendChild(compareBar);
  const hold = document.createElement("button");
  hold.type = "button"; hold.id = "stage-hold-before";
  hold.className = "studio-hold-before";
  hold.textContent = "Hold: before";
  hold.disabled = true;
  hold.setAttribute("aria-pressed", "false");
  let holdPrev = null;
  const holdOn = () => {
    if (!stageCompareReady) return;
    holdPrev = stageCompareMode;
    hold.setAttribute("aria-pressed", "true");
    applyStageCompare("before");
  };
  const holdOff = () => {
    if (holdPrev == null) return;
    hold.setAttribute("aria-pressed", "false");
    applyStageCompare(holdPrev); holdPrev = null;
  };
  hold.addEventListener("pointerdown", (e) => {
    e.preventDefault(); holdOn(); });
  for (const ev of ["pointerup", "pointerleave",
                    "pointercancel", "blur"])
    hold.addEventListener(ev, holdOff);
  hold.addEventListener("keydown", (e) => {
    if ((e.key === " " || e.key === "Enter") && !e.repeat) {
      e.preventDefault(); holdOn(); } });
  hold.addEventListener("keyup", (e) => {
    if (e.key === " " || e.key === "Enter") holdOff(); });
  toolbar.appendChild(hold);
  centre.appendChild(toolbar);
  const compare = $("stage-compare");
  if (compare) centre.appendChild(compare);
  const empty = document.createElement("p");
  empty.className = "hint stage-empty";
  empty.textContent = "Pick a character and plate (Sources), " +
    "then Composite preview — shadow, rim and XYZ light " +
    "edit in the inspector, chain below.";
  centre.appendChild(empty);
  const status = $("stage-status");
  if (status) centre.appendChild(status);
  const dock = document.createElement("div");
  dock.className = "stage-scopes-dock cc-scopes-dock";
  dock.innerHTML = '<div class="cc-scopes-head">' +
    "<h3>Scopes</h3>" +
    '<select id="stage-scope-mode" aria-label="Stage scope type">' +
    '<option value="histogram">Histogram</option>' +
    '<option value="waveform">Luma waveform</option></select>' +
    "</div>" +
    '<canvas id="stage-scopes" width="640" height="120" ' +
    'role="img" aria-label="Stage composite scopes"></canvas>';
  centre.appendChild(dock);
  // Right inspector: grouped, selective-open.
  const right = document.createElement("aside");
  right.className = "stage-inspector";
  right.setAttribute("aria-label", "Stage inspector");
  const group = (key, label, open) => {
    const box = document.createElement("details");
    box.className = "stage-group";
    box.dataset.stageGroup = key;
    box.open = !!open;
    box.innerHTML = `<summary>${label}</summary>`;
    const body = document.createElement("div");
    body.className = "stage-group-body";
    box.appendChild(body); right.appendChild(box);
    return body;
  };
  const labelOf = (id) => $(id) && $(id).closest("label");
  const placement = group("placement", "Placement", true);
  for (const id of ["stage-scale", "stage-cx", "stage-by"]) {
    const el = labelOf(id); if (el) placement.appendChild(el);
  }
  const shadow = group("shadow", "Shadow & rim", false);
  for (const id of ["stage-shadow-opacity",
                    "stage-shadow-softness", "stage-rim",
                    "stage-alpha-quality"]) {
    const el = labelOf(id); if (el) shadow.appendChild(el);
  }
  const light = group("light", "XYZ light", false);
  const align = labelOf("stage-light-align");
  if (align) light.appendChild(align);
  const lightRow = main.querySelector(".stage-light-row");
  if (lightRow) light.appendChild(lightRow);
  const grade = group("grade", "Finish grade", false);
  const lookLabel = labelOf("stage-look");
  if (lookLabel) grade.appendChild(lookLabel);
  const gradeHint = document.createElement("p");
  gradeHint.className = "hint";
  gradeHint.textContent = "Full looks, effects and layer chain " +
    "live in Color Correction — same job, no slider wall here.";
  grade.appendChild(gradeHint);
  const toolsDetails = main.querySelector("details.format-options");
  if (toolsDetails) {
    toolsDetails.classList.add("stage-group");
    toolsDetails.dataset.stageGroup = "tools";
    right.appendChild(toolsDetails);
  }
  grid.append(left, centre, right);
  // Bottom chain: character / plate / shadow / grade cards.
  const chain = document.createElement("div");
  chain.className = "stage-chain rel-rig-chain";
  chain.innerHTML = '<div class="rig-chain-head">' +
    "<h3>Stage chain</h3>" +
    '<span class="hint">Character over plate, shadow under, ' +
    "finish grade last — click a card to edit it.</span></div>";
  const strip = document.createElement("div");
  strip.className = "rig-chain-strip";
  strip.id = "stage-chain-strip";
  const cards = [
    ["character", "Character", "auto scale",
     "Bypass disabled: the engine always composites the " +
     "character — remove it in Sources instead.", null,
     { min: 0.05, max: 4, step: 0.05, label: "Scale",
       apply: (v) => { $("stage-scale").value = v;
         $("stage-scale").dispatchEvent(new Event("input")); } }],
    ["plate", "Plate", "no plate picked",
     "Bypass disabled: the plate is the background the " +
     "composite is built on.",
     "Amount disabled: plate has no strength in the stage " +
     "engine.", null],
    ["shadow", "Shadow", "opacity 0.55", null, null,
     { min: 0, max: 1, step: 0.05, label: "Amount",
       apply: (v) => { $("stage-shadow-opacity").value = v;
         $("stage-shadow-opacity")
           .dispatchEvent(new Event("input")); } }],
    ["grade", "Finish grade", "no finish look", null,
     "Amount disabled: a finish look has no strength in the " +
     "stage engine — grade strength lives in Color Correction.",
     null],
  ];
  for (const [key, cardName, meta, bypassWhy, amountWhy, amount]
       of cards) {
    const card = document.createElement("div");
    card.className = "rig-card stage-chain-card";
    card.dataset.stageCard = key;
    const top = document.createElement("div");
    top.className = "rig-card-top";
    const nameBtn = document.createElement("button");
    nameBtn.type = "button";
    nameBtn.className = "rig-card-name";
    nameBtn.textContent = cardName;
    nameBtn.addEventListener("click", () => selectStageCard(key));
    const eye = document.createElement("button");
    eye.type = "button";
    eye.className = "rig-bypass stage-chain-bypass";
    eye.textContent = "On";
    eye.setAttribute("aria-label", `Bypass ${cardName}`);
    if (bypassWhy) {
      eye.disabled = true; eye.title = bypassWhy;
      eye.setAttribute("aria-pressed", "true");
    } else {
      eye.setAttribute("aria-pressed", "true");
      eye.addEventListener("click", () => {
        if (key === "shadow") {
          const el = $("stage-shadow-opacity");
          if (Number(el.value) === 0) el.value = stagePrevShadow;
          else { stagePrevShadow = el.value; el.value = "0"; }
          el.dispatchEvent(new Event("input"));
        } else if (key === "grade") {
          const el = $("stage-look");
          if (!el.value && stagePrevLook) el.value = stagePrevLook;
          else { stagePrevLook = el.value; el.value = ""; }
          el.dispatchEvent(new Event("input"));
        }
        syncStageChain();
      });
    }
    top.append(nameBtn, eye);
    card.appendChild(top);
    const metaEl = document.createElement("span");
    metaEl.className = "rig-card-meta";
    metaEl.textContent = meta;
    card.appendChild(metaEl);
    const amtRow = document.createElement("label");
    amtRow.className = "rig-amount stage-chain-amount";
    amtRow.textContent = amount ? amount.label : "Amount";
    const amt = document.createElement("input");
    amt.type = "range";
    if (amount) {
      amt.min = amount.min; amt.max = amount.max;
      amt.step = amount.step;
      amt.setAttribute("aria-label", `${cardName} ${amount.label}`);
      amt.addEventListener("input", () => {
        amount.apply(amt.value); syncStageChain(); });
    } else {
      amt.disabled = true; amt.title = amountWhy || "";
      amt.setAttribute("aria-label",
        `${cardName} amount (disabled)`);
    }
    amtRow.appendChild(amt);
    card.appendChild(amtRow);
    if (bypassWhy || amountWhy) {
      const why = document.createElement("span");
      why.className = "hint stage-chain-why";
      why.textContent = bypassWhy || amountWhy;
      card.appendChild(why);
    }
    strip.appendChild(card);
  }
  chain.appendChild(strip);
  studio.append(head, grid, chain);
  section.insertBefore(studio, main);
  main.remove();
  if (ccCard) ccCard.remove();
  if (looksPanel) looksPanel.remove();
  selectStageDeck("sources");
  selectStageCard("character");
  syncStageChain();
  drawStageScopes();
  for (const id of ["stage-char", "stage-plate", "stage-scale",
                    "stage-shadow-opacity", "stage-look"])
    $(id).addEventListener("input", syncStageChain);
  $("stage-look").addEventListener("change", syncStageChain);
  const scopeMode = $("stage-scope-mode");
  if (scopeMode)
    scopeMode.addEventListener("change", drawStageScopes);
  const img = $("stage-img");
  if (img) img.addEventListener("load", () => {
    syncStageChain(); drawStageScopes(); });
}
buildCcPhase3();
buildStageShell();

// ---- Unified Workspace Phase 1 (John 2026-12-24) ------------------
// One frame: preview + transport + timeline mount once and never
// unmount; Generate/Relight/Stage/Color modes swap rail panels only.
// Existing studio subtrees are moved, never rebuilt (ids/handlers/
// settings preserved); their internal centres are CSS-hidden so the
// programme preview is the only preview.
let wsMode = "relight";
function wsSyncPreview() {
  const img = $("tl-preview");
  if (!img) return;
  const sources = {
    relight: ["rel-overlay", "rel-frame"],
    // Grade over the composite/relit frame: before a grade
    // render exists the programme shows what it will grade.
    color: ["cc-after", "stage-img", "rel-overlay", "rel-frame"],
    // Composite ALWAYS; before it exists the source/plate frame
    // shows by default — never a void.
    stage: ["stage-img", "stage-plate-preview-img",
            "rel-overlay", "rel-frame"],
    generate: ["gen-poster", "gen-preview-img"],
  }[wsMode] || [];
  for (const id of sources) {
    const el = $(id);
    const src = el && (el.currentSrc || el.src);
    if (src && !src.endsWith("/")) {
      if (img.src !== src) img.src = src;
      const empty = $("tl-preview-empty");
      if (empty) empty.hidden = true;
      return;
    }
  }
}
function setWorkspaceMode(mode) {
  if (!WS_MODES.includes(mode)) return;
  wsMode = mode;
  document.querySelectorAll("[data-ws-mode]").forEach((b) => {
    const on = b.dataset.wsMode === mode;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll("[data-ws-panel]").forEach((p) => {
    p.hidden = p.dataset.wsPanel !== mode;
  });
  document.querySelectorAll("[data-ws-left]").forEach((p) => {
    p.hidden = p.dataset.wsLeft !== mode;
  });
  // Every mode owns its left rail now (Phase 3); the old
  // timeline sources/inspector rails stay parked hidden.
  const sources = document.querySelector(".tl-sources");
  if (sources) sources.hidden = true;
  const rail = document.querySelector(".tl-inspector-rail");
  if (rail) rail.hidden = true;
  const stageLanes = $("ws-stage-lanes");
  if (stageLanes) stageLanes.hidden = mode !== "stage";
  const ccLanes = $("ws-cc-lanes");
  if (ccLanes) ccLanes.hidden = mode !== "color";
  if (mode === "stage" &&
      typeof wsStageAutoOffer === "function") wsStageAutoOffer();
  const genRun = $("ws-gen-run");
  if (genRun) genRun.hidden = mode !== "generate";
  const rig = $("ws-rig-lanes");
  if (rig) rig.hidden = mode !== "relight";
  const genStatus = $("ws-gen-status");
  if (genStatus) genStatus.hidden = mode !== "generate";
  document.querySelectorAll(
    "#ws-preview .light-handle").forEach((el) => {
      el.hidden = mode !== "relight";
    });
  // Playhead/selection untouched: preview, transport and timeline
  // nodes are never moved or rebuilt on a mode switch.
  wsSyncPreview();
  if (mode === "color" && typeof refreshCcJobInfo === "function")
    refreshCcJobInfo();
}
function initUnifiedWorkspace() {
  const left = $("ws-left"), right = $("ws-right");
  if (!left || !right) return;
  const sources = document.querySelector(".tl-sources");
  if (sources) left.appendChild(sources);
  const rail = document.querySelector(".tl-inspector-rail");
  if (rail) left.appendChild(rail);
  const previewBox = $("tl-preview-box");
  if (previewBox) $("ws-preview").appendChild(previewBox);
  const transport = document.querySelector(".tl-transport");
  if (transport) $("ws-transport").appendChild(transport);
  const host = $("tl-editor-host");
  if (host) $("ws-timeline").appendChild(host);
  for (const mode of WS_MODES) {
    const section = $("section-" + mode);
    const panel = document.querySelector(
      `[data-ws-panel="${mode}"]`);
    if (section && panel) panel.appendChild(section);
  }
  document.querySelectorAll("[data-ws-mode]").forEach((b) =>
    b.addEventListener("click", () => setWorkspaceMode(b.dataset.wsMode)));
  const exp = $("ws-export");
  if (exp) exp.addEventListener("click", () =>
    setWorkspaceMode("export"));
  setWorkspaceMode(wsMode);
}
// ---- Unified Workspace Phase 2: Generate + Relight modes --------
// Generate splits rails (source+passes left, profile/speed/output
// right, primary action in top bar, progress in timeline status).
// Relight: looks left, inspector right, rig chain as timeline lane
// group, light handles overlay the programme preview, scopes in a
// collapsed dock. Nodes moved, never rebuilt.
function initWorkspacePhase2() {
  const genLeft = document.querySelector(
    '[data-ws-left="generate"]');
  const relLeft = document.querySelector(
    '[data-ws-left="relight"]');
  const gen = $("section-generate");
  if (gen && genLeft && !genLeft.dataset.done) {
    genLeft.dataset.done = "1";
    const srcRow = $("gen-input") &&
      $("gen-input").closest(".row");
    const head = document.createElement("h3");
    head.textContent = "Source clip";
    genLeft.appendChild(head);
    if (srcRow) genLeft.appendChild(srcRow);
    const passes = $("gen-pass-cards") &&
      $("gen-pass-cards").closest("details");
    if (passes) genLeft.appendChild(passes);
    for (const id of ["gen-contact-sheet", "gen-previews"]) {
      const el = $(id); if (el) genLeft.appendChild(el);
    }
    const status = $("ws-gen-status");
    const progress = $("gen-progress");
    if (status && progress) status.appendChild(progress);
    const topRun = $("ws-gen-run");
    if (topRun) topRun.addEventListener("click", () => {
      const run = $("gen-run"); if (run) run.click();
    });
  }
  const looks = $("rel-looks-column");
  if (looks && relLeft && !relLeft.dataset.done) {
    relLeft.dataset.done = "1";
    relLeft.appendChild(looks);
    // Rig chain -> timeline lane group (lanes stay mounted below).
    const rig = $("rel-rig-chain"), lanes = $("ws-rig-lanes");
    if (rig && lanes) lanes.appendChild(rig);
    // Hold-before + scopes out of hidden centre: hold into right
    // inspector head, scopes into collapsed dock there.
    const tools = $("rel-tools-column");
    const hold = $("rel-hold-before");
    if (tools && hold) tools.insertBefore(hold, tools.firstChild);
    const scopes = $("rel-scopes-wrap");
    if (tools && scopes) {
      const dock = document.createElement("details");
      dock.className = "ws-scopes-dock";
      dock.innerHTML = "<summary>Scopes</summary>";
      dock.appendChild(scopes);
      tools.appendChild(dock);
    }
    // Light handles overlay programme preview (drag math reads
    // ws-preview rect); extra handles re-render into same host.
    const preview = $("ws-preview");
    if (preview && lightHandle) {
      preview.appendChild(lightHandle);
      if (typeof renderLightHandles === "function")
        renderLightHandles();
      if (typeof syncLightHandle === "function")
        syncLightHandle();
    }
  }
}
// ---- Unified Workspace Phase 3: Stage + Color + flow wiring ----
// Stage: sources left, inspector right, composite always in the
// programme preview, stage chain as timeline lane group. Color:
// looks left, tools/inspector right, CC chain as lane group,
// scopes collapsed dock, history/gallery/snapshots/draft as
// collapsed left-rail decks (never centre). Flow: one project
// state — rig key light drives stage shadow geometry (XYZ pad
// is the named override), job alpha auto-offered in Stage,
// clean-plate background one click. Nodes moved, never rebuilt.
function wsRigKeyToStageXyz(azimuth, elevation) {
  // Mirror of amvfx.character_stage.rig_key_light_position:
  // azimuth 0 front, 90 right, 180 back, 270 left.
  const az = ((azimuth % 360) + 360) % 360 * Math.PI / 180;
  const elDeg = Math.max(-80, Math.min(85, elevation));
  const el = elDeg * Math.PI / 180;
  const horiz = 1.6 * Math.cos(el);
  return [horiz * Math.sin(az),
          0.35 + (Math.sin(el) + 0.5) * 1.1,
          horiz * Math.cos(az)];
}
function wsSyncStageShadowFromRig() {
  const follow = $("stage-follow-key");
  if (!follow || !follow.checked) return;
  const az = Number(($("rel-az") || {}).value);
  const el = Number(($("rel-el") || {}).value);
  if (!Number.isFinite(az) || !Number.isFinite(el)) return;
  const [x, y, z] = wsRigKeyToStageXyz(az, el);
  const set = (id, v) => {
    const elx = $(id);
    if (elx) { elx.value = v.toFixed(2);
      elx.dispatchEvent(new Event("input")); }
  };
  set("stage-light-x", x); set("stage-light-y", y);
  set("stage-light-z", z);
  const align = $("stage-light-align");
  if (align) align.value = "";
  const hint = $("stage-light-hint");
  if (hint) hint.textContent =
    `Shadow follows the Relight key light (azimuth ` +
    `${Math.round(az)}°, elevation ${Math.round(el)}°): ` +
    "shadow falls opposite the key. Untick Follow rig key " +
    "to override with the XYZ pad.";
}
function wsStageAutoOffer() {
  // Alpha from the job, auto-offered: character defaults to the
  // current job (its alpha plate) when nothing is picked yet.
  const job = (($("rel-job") || {}).value ||
               ($("cc-job") || {}).value || "").trim();
  const char = $("stage-char");
  if (job && char && !char.value.trim()) {
    char.value = job;
    char.dispatchEvent(new Event("input"));
    const status = $("stage-status");
    if (status && !status.textContent)
      status.textContent = "Character = current job alpha " +
        "(auto). Replace background: Use clean plate, or pick " +
        "a plate in Sources.";
  }
  wsSyncStageShadowFromRig();
  wsSyncPreview();
}
function wsDeck(label, el) {
  const dock = document.createElement("details");
  dock.className = "ws-rail-deck";
  dock.innerHTML = `<summary>${label}</summary>`;
  if (el) dock.appendChild(el);
  return dock;
}
function initWorkspacePhase3() {
  const stageLeft = document.querySelector(
    '[data-ws-left="stage"]');
  const colorLeft = document.querySelector(
    '[data-ws-left="color"]');
  // --- Stage mode ---
  const browser = document.querySelector(".stage-browser");
  if (browser && stageLeft && !stageLeft.dataset.done) {
    stageLeft.dataset.done = "1";
    stageLeft.appendChild(browser);
    const chain = document.querySelector(".stage-chain");
    const lanes = $("ws-stage-lanes");
    if (chain && lanes) lanes.appendChild(chain);
    const inspector = document.querySelector(
      ".stage-inspector");
    const hold = $("stage-hold-before");
    if (inspector && hold)
      inspector.insertBefore(hold, inspector.firstChild);
    const scopes = document.querySelector(
      ".stage-scopes-dock");
    if (inspector && scopes)
      inspector.appendChild(wsDeck("Scopes", scopes));
    // Follow-rig-key toggle at the head of the XYZ light group:
    // the pad becomes the named override.
    const lightGroup = document.querySelector(
      '[data-stage-group="light"] .stage-group-body');
    if (lightGroup && !$("stage-follow-key")) {
      const label = document.createElement("label");
      label.className = "check ws-follow-key";
      label.innerHTML =
        '<input type="checkbox" id="stage-follow-key" checked> ' +
        "Follow rig key light — shadow direction follows " +
        "Relight (untick to override with XYZ pad)";
      lightGroup.insertBefore(label, lightGroup.firstChild);
      $("stage-follow-key").addEventListener("change", (e) => {
        const on = e.target.checked;
        for (const id of ["stage-light-x", "stage-light-y",
                          "stage-light-z", "stage-light-align"]) {
          const el = $(id); if (el) el.disabled = on;
        }
        const pad = $("stage-light-pad");
        if (pad) pad.classList.toggle("ws-pad-override-off", on);
        if (on) wsSyncStageShadowFromRig();
      });
      for (const id of ["stage-light-x", "stage-light-y",
                        "stage-light-z", "stage-light-align"]) {
        const el = $(id); if (el) el.disabled = true;
      }
      for (const id of ["rel-az", "rel-el"]) {
        const el = $(id);
        if (el) el.addEventListener("input",
          wsSyncStageShadowFromRig);
      }
      wsSyncStageShadowFromRig();
    }
  }
  // --- Color mode ---
  const looks = document.querySelector(".cc-looks");
  if (looks && colorLeft && !colorLeft.dataset.done) {
    colorLeft.dataset.done = "1";
    colorLeft.appendChild(looks);
    // History/gallery/snapshots/draft: collapsed rail decks,
    // never centre (the v0.300 photo-1 failure).
    for (const [label, el] of [
        ["Draft recovery", $("cc-draft-banner")],
        ["Snapshots", $("cc-snapshots")],
        ["Gallery stills",
         document.querySelector(".cc-gallery")]]) {
      if (el) { el.hidden = false;
        colorLeft.appendChild(wsDeck(label, el)); }
    }
    const history = $("cc-history-panel");
    if (history) { history.open = false;
      colorLeft.appendChild(history); }
    const draftStatus = $("cc-draft-status");
    if (draftStatus) colorLeft.appendChild(draftStatus);
    const chainbar = document.querySelector(".cc-chainbar");
    const lanes = $("ws-cc-lanes");
    if (chainbar && lanes) lanes.appendChild(chainbar);
    const right = document.querySelector(".cc-right");
    const hold = $("cc-hold-before");
    if (right && hold)
      right.insertBefore(hold, right.firstChild);
    const scopes = document.querySelector(
      ".cc-centre .cc-scopes-dock");
    if (right && scopes)
      right.appendChild(wsDeck("Scopes", scopes));
  }
}

// ---- Unified Workspace Phase 4: Export all pieces --------------
// Export mode: piece-group checkboxes + exclusive format +
// destination in the right inspector; progress in the timeline
// status strip; preview/timeline never unmount.
function wsExportGroups() {
  return [...document.querySelectorAll("[data-ws-piece]")]
    .filter((c) => c.checked).map((c) => c.dataset.wsPiece);
}
async function wsExportPieces() {
  const status = $("ws-export-status");
  const result = $("ws-export-result");
  const say = (t) => {
    if (status) { status.hidden = false; status.textContent = t; }
    timelineStatus(t);
  };
  if (!relTimeline) {
    say("Load a job first — there is no timeline to export.");
    return;
  }
  const groups = wsExportGroups();
  if (!groups.length) {
    say("Tick at least one piece group to export.");
    return;
  }
  if (typeof syncTimelineFromStudio === "function")
    syncTimelineFromStudio();
  const job = ($("rel-job") || {}).value?.trim() ||
    relTimeline.job_dir || "";
  const dest = ($("ws-export-dest") || {}).value?.trim() || "";
  say("Exporting pieces…");
  const started = await api("POST",
    "/api/timeline/export-pieces",
    {timeline: relTimeline, job_dir: job, groups,
     output_mode: ($("ws-export-mode") || {}).value ||
       "sequence",
     out_dir: dest || undefined,
     frame_range: typeof workAreaPayload === "function"
       ? workAreaPayload(job) : undefined})
    .catch((e) => ({error: e.message}));
  if (!started || started.error || !started.job_id) {
    say("Export pieces unavailable (" +
      ((started && started.error) || "no job started") + ")");
    return;
  }
  for (;;) {
    await new Promise((r) => setTimeout(r, 400));
    const poll = await api("GET",
      "/api/job?id=" + encodeURIComponent(started.job_id))
      .catch(() => null);
    if (!poll) continue;
    if (poll.stage) say(poll.stage);
    if (poll.status === "done") {
      const r = poll.result || {};
      const pieces = (r.pieces || []).length;
      const skipped = (r.skipped || []).map(
        (s) => s.piece + ": " + s.reason).join("; ");
      say(`Exported ${pieces} piece(s) → ${r.out_dir || ""}` +
        (r.manifest_path ? ` · manifest ${r.manifest_path}` : ""));
      if (result) result.textContent =
        `${pieces} piece(s): ` +
        (r.pieces || []).map((p) => p.id).join(", ") +
        (skipped ? ` · skipped — ${skipped}` : "") +
        ((r.warnings || []).length
          ? ` · ⚠ ${r.warnings.join("; ")}` : "");
      return;
    }
    if (poll.status === "error" || poll.status === "cancelled") {
      say("Export pieces " + poll.status + ": " +
        (poll.error || poll.stage || ""));
      return;
    }
  }
}
function initWorkspacePhase4() {
  const run = $("ws-export-run");
  if (run && !run.dataset.done) {
    run.dataset.done = "1";
    run.addEventListener("click", wsExportPieces);
  }
}
initUnifiedWorkspace();
initWorkspacePhase2();
initWorkspacePhase3();
initWorkspacePhase4();
setWorkspaceMode(wsMode);
// Programme preview stays fresh: preset/look/stage renders change
// their studio img src; mirror into the one preview immediately.
if (typeof MutationObserver !== "undefined") {
  const obs = new MutationObserver(() => wsSyncPreview());
  for (const id of ["rel-overlay", "rel-frame", "cc-after",
                    "stage-img"]) {
    const el = $(id);
    if (el) obs.observe(el, {attributes: true,
      attributeFilter: ["src", "hidden"]});
  }
}
