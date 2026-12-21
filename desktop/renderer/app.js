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
let relightOverlays = [];
let relightSelectedOverlay = "";
let relightActivePresetId = "";
let relightKnownPasses = null; // null = unknown (badge only)
let relTimeline = null;
let relTimelineSelected = "";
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

async function api(method, route, body) {
  if (window.amvfx) return window.amvfx.api(method, route, body);
  const res = await fetch(route, {
    method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  return res.json();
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
const runningBars = new Set();
async function runJob(kind, body, barId) {
  if (runningBars.has(barId))
    throw new Error("already running — wait for it to finish");
  runningBars.add(barId);
  try { return await runJobInner(kind, body, barId); }
  finally { runningBars.delete(barId); }
}
async function runJobInner(kind, body, barId) {
  const bar = $(barId);
  const fill = bar.querySelector(".progress-fill");
  const stage = bar.querySelector(".progress-stage");
  const pct = bar.querySelector(".progress-pct");
  bar.hidden = false;
  bar.classList.remove("done", "error");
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
  try { started = await api("POST", "/api/job/start", { kind, ...body }); }
  catch (e) { bar.classList.add("error"); set(100, "Failed to start");
    throw e; }
  if (!started || started.error || !started.job_id) {
    bar.classList.add("error");
    throw new Error((started && started.error) || "job did not start");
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
        throw new Error("lost contact with the AMVFX engine"); }
      continue;
    }
    if (job.error && !job.status) { hideCancel(); bar.classList.add("error"); throw new Error(job.error); }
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
      throw new Error(job.stage || job.error || "cancelled");
    }
    if (job.status === "done") {
      hideCancel();
      bar.classList.add("done"); set(100, "Done");
      setTimeout(() => { if (bar._jobSeq === jobSeq) bar.hidden = true; }, 1600);
      return job.result;
    }
    if (job.status === "error") {
      hideCancel();
      bar.classList.add("error");
      set(job.percent, "Error: " + (job.error || "job failed"));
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
function pauseOffscreenPlayers(activeSection, reason) {
  if (!sectionPlayers) return;
  for (const [section, player] of Object.entries(sectionPlayers)) {
    if (section === activeSection || !player.playing) continue;
    player.pause();
    const status = $(player.pre + "-status");
    if (status) status.textContent =
      "Preview paused (" + reason + ") — your place is kept; " +
      "press Play to resume.";
  }
}
function goto(section) {
  document.querySelectorAll("#nav-items button").forEach((b) =>
    b.classList.toggle("active", b.dataset.section === section));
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
}
document.querySelectorAll("#nav-items button").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.section)));
document.querySelectorAll("[data-goto]").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.goto)));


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

const THEME_ACCENTS = {
  midnight: ["#ff2e63", "#08d9d6"], sakura: ["#ff7eb6", "#ffd166"],
  neon: ["#00e5ff", "#ff2e63"], mono: ["#f4f1ff", "#8a8a8a"],
  sunset: ["#ff7b00", "#ff2e63"], forest: ["#2ee66b", "#08d9d6"],
};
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
  // Mark the active theme / accent pair so Customize shows state.
  document.querySelectorAll("[data-theme]").forEach((b) => {
    const on = b.dataset.theme === (s.theme || "midnight");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  document.querySelectorAll("[data-accent]").forEach((b) => {
    const on = b.dataset.accent === (s.accent || "#ff2e63") &&
               b.dataset.accent2 === (s.accent2 || "#08d9d6");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  // Nav layout / density are toggle groups too: mark the active one
  // like theme/accent (they showed no state at all before).
  document.querySelectorAll("[data-nav]").forEach((b) => {
    const on = b.dataset.nav === (s.nav_layout || "vertical");
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
  });
  document.querySelectorAll("[data-density]").forEach((b) => {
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
    img.src = await fileUrl(p.path);
    if (seq !== el._thumbSeq) return;
    const label = document.createElement("span");
    label.textContent = p.label;
    btn.append(img, label);
    btn.addEventListener("click", () => onPick(p));
    el.appendChild(btn);
  }
}

function renderPresets() {
  $("preset-list").innerHTML = state.presets.map((p) =>
    `<div class="card"><h3>${esc(p.label)}</h3>
     <p>Preview it on your clip in Anime Relight, click to apply.</p>
     <button data-preset="${esc(p.id)}">Use in Relight</button></div>`).join("");
  document.querySelectorAll("[data-preset]").forEach((b) =>
    b.addEventListener("click", () => {
      goto("relight"); renderRelight(b.dataset.preset);
    }));
  $("custom-preset-list").innerHTML = state.custom_presets.length
    ? state.custom_presets.map((name) =>
      `<div class="card"><h3>${esc(name)}</h3><p>Your custom preset.</p>
       <button data-use-custom="${esc(name)}">Use in Relight</button>
       <button data-duplicate-preset="${esc(name)}"
         aria-label="Duplicate custom preset ${esc(name)}">Duplicate</button>
       <button data-export-preset="${esc(name)}">Export file</button>
       <button data-del-preset="${esc(name)}">Delete</button></div>`).join("")
    : `<div class="card"><p>No custom presets yet — dial in a look in
       Anime Relight and save it.</p></div>`;
  // Saved custom presets could only be exported/deleted -- there was
  // no way to actually apply one.  Same path as a built-in preset.
  document.querySelectorAll("[data-use-custom]").forEach((b) =>
    b.addEventListener("click", () => {
      goto("relight"); renderRelight(b.dataset.useCustom);
    }));
  // Duplicate: tweak a variant without overwriting the original.
  document.querySelectorAll("[data-duplicate-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const presetName = b.dataset.duplicatePreset;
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
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
      $("preset-status").textContent =
        `Duplicated “${presetName}” as “${r.saved}” — ` +
        "the original is untouched.";
    }));
  document.querySelectorAll("[data-export-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const r = await api("POST", "/api/custom-preset",
        { export: b.dataset.exportPreset }).catch((e) => ({ error: e.message }));
      if (!r || r.error || !r.export) return alert((r && r.error) || "export failed");
      downloadJson(r.export,
        b.dataset.exportPreset.replace(/[^\w-]+/g, "-") + ".amvfx-preset.json");
    }));
  document.querySelectorAll("[data-del-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const presetName = b.dataset.delPreset;
      // One misclick used to destroy a kept-forever preset with no
      // confirm, and an error response set custom_presets to
      // undefined so renderPresets threw and broke the list.
      if (!confirm(`Delete custom preset “${presetName}”? ` +
          "This cannot be undone — export it first if you want a copy."))
        return;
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
      if (r.custom_preset_settings)
        state.custom_preset_settings = r.custom_preset_settings;
      renderPresets();
      $("preset-status").textContent =
        `Deleted custom preset “${r.deleted || presetName}”.`;
    }));
  renderLookCards(); // studio Looks column follows preset state
}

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

function renderExtensions() {
  // present === false: the payload is not in the app folder (e.g. a
  // packaged build missing it). The card used to read "enabled"
  // anyway, so a Blender add-on that could never sync looked fine.
  $("extension-list").innerHTML = state.extensions.map((e) =>
    `<div class="card"><div class="ext-head"><h3>${esc(e.name)}</h3>
      <span class="pill ${e.present === false ? "warn" : e.enabled ? "on" : ""}">${
        e.present === false ? "payload missing"
          : e.enabled ? "enabled" : "off"}</span></div>
     <p><b>${esc(e.host)}</b> · v${esc(e.version)}${e.builtin ? "" : " · custom"}</p>
     <p>${esc(e.description)}</p><p class="hint">${
       e.present === false
         ? "Not found in the app folder (" + esc(e.entry || "") +
           ") — re-run the installer (Install / Update) to repair " +
           "the payload; Sync cannot copy what is not there."
         : esc(e.install_hint || "")}</p>
     <button data-ext="${esc(e.id)}" data-on="${e.enabled ? 0 : 1}">
       ${e.enabled ? "Disable" : "Enable"}</button></div>`).join("");
  document.querySelectorAll("[data-ext]").forEach((b) =>
    b.addEventListener("click", async () => {
      b.disabled = true;
      const r = await api("POST", "/api/extension/toggle",
        { id: b.dataset.ext, enabled: b.dataset.on === "1" })
        .catch((e) => ({ error: e.message }));
      if (!r || r.error || !Array.isArray(r.extensions)) {
        b.disabled = false;
        alert("Extension toggle failed: " +
          ((r && r.error) || "engine returned no extension list"));
        return;
      }
      state.extensions = r.extensions; renderExtensions();
    }));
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
  if (!fresh || fresh.error || !fresh.settings)
    throw new Error((fresh && fresh.error) || "engine returned no status");
  state = fresh;
  lastStatusRefreshAt = new Date().toLocaleTimeString();
  $("version").textContent = "v" + state.version + " · desktop";
  $("home-status").textContent =
    `Engine ready · ${state.extensions.filter((e) => e.enabled).length} ` +
    `extensions enabled · ${state.custom_presets.length} custom presets`;
  applySettings(state.settings);
  renderSettingsNote();
  renderPresets(); renderExtensions(); renderModels(); renderDeviceHint();
  renderFfmpegStatus(state.ffmpeg);
  renderHistory(state.history);
  // A pass-tool list that failed to load at startup (engine not
  // ready yet) repopulates on the next successful status refresh
  // instead of staying empty until relaunch.
  if (typeof loadPassTools === "function") loadPassTools();
  return true;
}

// ---- recent jobs (Generate history/library) ----
function renderHistory(entries) {
  const el = $("gen-history");
  if (!el) return;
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
    max_width: Number($("gen-max-width").value) };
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
$("gen-run").addEventListener("click", async () => {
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
    const r = await runJob("generate", {
      input: input, profile: $("gen-profile").value,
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
      resume: $("gen-resume").checked },
      "gen-progress");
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
  } finally { setRelJobBusy(false); }
}
$("rel-previews-btn").addEventListener("click", loadPresetPreviews);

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
    shadow_tint: $("rel-shadow-tint").value,
    shadow_tint_strength: Number($("rel-shadow-tint-strength").value),
    alpha_bypass: $("rel-alpha-bypass").checked,
    key: { name: "key", azimuth: az, elevation: el,
           intensity: Number($("rel-int").value),
           color: $("rel-color").value },
  };
  if ($("rel-anim").checked) {
    settings.animation = { easing: $("rel-easing").value,
      loop: $("rel-anim-loop").value, end: { key: {
      azimuth: Number($("rel-end-az").value),
      elevation: Number($("rel-end-el").value),
      intensity: Number($("rel-end-int").value),
      color: $("rel-end-color").value } } };
    if ($("rel-mid").checked) {
      settings.animation.mid_at = Number($("rel-mid-at").value);
      settings.animation.mid = { key: {
        azimuth: Number($("rel-mid-az").value),
        elevation: Number($("rel-mid-el").value),
        intensity: Number($("rel-mid-int").value),
        color: $("rel-mid-color").value } };
    }
  }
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
    "resize_height", "resize_percent", "lock_aspect", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "jpeg_quality",
    "png_compression", "starting_frame", "skip_existing"],
  video: ["channels", "premultiplied", "resize_width",
    "resize_height", "resize_percent", "lock_aspect", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "rate_control",
    "bitrate_mbps", "max_bitrate_mbps", "keyframe_distance",
    "codec_profile", "codec_level", "hardware_encoding",
    "prores_profile"],
  exr: ["channels", "premultiplied", "resize_width",
    "resize_height", "resize_percent", "lock_aspect", "crop_top",
    "crop_bottom", "crop_left", "crop_right", "starting_frame",
    "skip_existing", "exr_depth", "exr_compression"],
};
function buildFormatOptions(prefix) {
  const host = $(prefix + "-format-options");
  if (!host || host.children.length) return;
  host.innerHTML = FORMAT_OPTION_FIELDS.map(
    ([key, label, kind, def, range]) => {
    const id = `${prefix}-fo-${key}`;
    if (kind === "select")
      return `<label>${label} <select id="${id}">` +
        def.map(([v, t]) => `<option value="${v}">${t}</option>`).join("") +
        "</select></label>";
    if (kind === "check")
      return `<label class="check"><input type="checkbox" id="${id}"` +
        (def ? " checked" : "") + `> ${label}</label>`;
    const bounds = range
      ? ` min="${range[0]}" max="${range[1]}" step="${range[2]}"` : "";
    return `<label>${label} <input type="${kind}" id="${id}"` +
      ` value="${def}"${bounds}></label>`;
  }).join("");
  // Persist on change (like the rest of the Output Module), so
  // closing the app keeps Format Options; an invalid field is
  // named and that change is not saved.
  host.querySelectorAll("input, select").forEach((el) =>
    el.addEventListener("change", () => saveFormatOptions(prefix)));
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
}
["rel-output-mode", "rel-imgfmt", "rel-container", "rel-codec"].forEach(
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
  const set = (id, v) => { if (v !== undefined && $(id)) $(id).value = v; };
  set("rel-az", key.azimuth); set("rel-el", key.elevation);
  set("rel-int", key.intensity); set("rel-color", key.color);
  set("rel-cel", st.cel_steps); set("rel-spec", st.specular_strength);
  set("rel-shadow", st.shadow_strength); set("rel-glow", st.glow_strength);
  set("rel-style", st.style); set("rel-gobo", st.gobo_pattern);
  set("rel-gobo-strength", st.gobo_strength);
  set("rel-gobo-angle", st.gobo_angle); set("rel-gobo-scale", st.gobo_scale);
  set("rel-gobo-softness", st.gobo_softness);
  set("rel-gobo-image", st.gobo_image || "");
  set("rel-rays", st.god_rays_strength);
  set("rel-rays-falloff", st.god_rays_falloff);
  set("rel-shadow-tint", st.shadow_tint);
  set("rel-shadow-tint-strength", st.shadow_tint_strength);
  $("rel-alpha-bypass").checked = st.alpha_bypass === true ||
    st.composite_alpha === false;
  // Animation controls: a preset without animation turns it off,
  // so Render does not silently keep the previous look's move.
  const anim = (st.animation && typeof st.animation === "object")
    ? st.animation : {};
  const animKey = (frame) => (frame && frame.key) || {};
  $("rel-anim").checked = !!(anim.end && anim.end.key);
  set("rel-easing", anim.easing); set("rel-anim-loop", anim.loop);
  set("rel-end-az", animKey(anim.end).azimuth);
  set("rel-end-el", animKey(anim.end).elevation);
  set("rel-end-int", animKey(anim.end).intensity);
  set("rel-end-color", animKey(anim.end).color);
  $("rel-mid").checked = !!(anim.mid && anim.mid.key);
  set("rel-mid-at", anim.mid_at);
  set("rel-mid-az", animKey(anim.mid).azimuth);
  set("rel-mid-el", animKey(anim.mid).elevation);
  set("rel-mid-int", animKey(anim.mid).intensity);
  set("rel-mid-color", animKey(anim.mid).color);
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
    also_exr: $("rel-also-exr").checked };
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
    `Relit ${r.frames} frame(s) using passes: ${(r.used_passes || []).join(", ")}` +
    ((r.derived || []).length ? ` · derived: ${r.derived.join(", ")}` : "") +
    (r.output_mode === "video" ? ` · video: ${r.relit_video} @ ${r.fps} fps`
                               : ` · sequence: ${r.relit_dir}`) +
    ((r.warnings || []).length
      ? ` · ⚠ ${r.warnings.join("; ")}` : "") +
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
async function checkUpdates() {
  const seq = ++updateCheckSeq;
  $("update-status").textContent = "Checking GitHub…";
  let info;
  try { info = await api("GET", "/api/update/check"); }
  catch (e) { info = { error: e.message }; }
  if (seq !== updateCheckSeq) return info; // a newer check owns the UI
  if (!info) info = { error: "no reply from the engine" };
  if (info.error) {
    $("update-status").textContent = "Update check failed: " + info.error;
    return info;
  }
  $("update-status").textContent = info.update_available
    ? `Update available: v${info.current} → v${info.latest}. ` +
      `Settings, custom presets, models and venv are preserved.`
    : `AMVFX v${info.current} is up to date.`;
  const notes = [...(info.model_changes || []).map((c) =>
      `Model ${c.change}: ${c.model} — ${c.detail}`),
    ...(info.recent_commits || []).map((c) => `${c.sha} ${c.message}`)];
  $("update-notes").innerHTML = notes.map((n) => `<li>${esc(n)}</li>`).join("");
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
    // "skipped" = payload missing from the app folder: that host
    // copy is NOT at the app version, so it must not read as success.
    const bad = rows.filter((e) =>
      e.status === "error" || e.status === "skipped");
    $("update-notes").innerHTML = rows.map((e) =>
      `<li>${esc(e.name)}: ${esc(e.status)}` +
      (e.detail ? ` — ${esc(e.detail)}` : "") + "</li>").join("");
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
    saveSettings({
      auto_update: $("upd-auto").checked,
      update_interval_hours: Number(interval),
      update_countdown_seconds: Number(countdown),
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
  const tick = async () => {
    if (left > 0) {
      $("countdown-text").textContent =
        `AMVFX ${latest} will auto-update in ${left}s — your ` +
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
document.querySelectorAll("[data-theme]").forEach((b) =>
  b.addEventListener("click", () => {
    const pair = THEME_ACCENTS[b.dataset.theme] || [];
    customizeSave({ theme: b.dataset.theme,
                    accent: pair[0], accent2: pair[1] });
  }));
document.querySelectorAll("[data-accent]").forEach((b) =>
  b.addEventListener("click", () => customizeSave(
    { accent: b.dataset.accent, accent2: b.dataset.accent2 })));
reducedMotionQuery.addEventListener("change", () =>
  applySettings(state.settings));
document.querySelectorAll("[data-nav]").forEach((b) =>
  b.addEventListener("click", () =>
    customizeSave({ nav_layout: b.dataset.nav })));
document.querySelectorAll("[data-density]").forEach((b) =>
  b.addEventListener("click", () =>
    customizeSave({ density: b.dataset.density })));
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
  } catch (e) {
    $("set-status").textContent = "Save failed: " + e.message;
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
});
$("set-import").addEventListener("click", () =>
  $("set-import-file").click());
$("set-import-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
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
  } catch (err) {
    $("set-status").textContent = "Import failed: " + err.message;
  }
});

// ---- hero particle loop (original canvas animation) ----
(function heroLoop() {
  const canvas = $("hero-canvas");
  const ctx = canvas.getContext("2d");
  let parts = [], last = 0, wasDrawing = false, accentRgb = null;
  let accentKey = null, cssW = 0, cssH = 0;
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
    parts = Array.from({ length: 70 }, () => ({
      x: Math.random() * cssW, y: Math.random() * cssH,
      r: Math.random() * 2.4 + .6,
      s: (Math.random() * .9 + .25) * 60, // px/second (was px/frame)
      accent: Math.random() < .5 ? 0 : 1 }));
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
      if (p.wrapped) { p.x = Math.random() * canvas.width; p.wrapped = false; }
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
    this.video = $(prefix + "-video");
    this.img = $(prefix + "-frame");
    this.overlay = $(prefix + "-overlay");
    this.seek = $(prefix + "-seek");
    this.bind();
  }
  bind() {
    const p = this.pre;
    $(p + "-play").addEventListener("click", () => this.toggle());
    $(p + "-prev").addEventListener("click", () => this.step(-1));
    $(p + "-next").addEventListener("click", () => this.step(1));
    $(p + "-speed").addEventListener("change", (e) => {
      this.speed = Number(e.target.value);
      this.video.playbackRate = this.speed;
      if (this.playing && this.mode === "sequence") this.playSeq();
    });
    this.speed = 1;
    $(p + "-mute").addEventListener("click", () => this.toggleMute());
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
    this.video.addEventListener("click", () => this.toggle());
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
      "0:00.00 of 0:00.00, frame 0");
    $(this.pre + "-time").textContent = "0:00.00 / 0:00.00 · frame 0";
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
  syncMute() {
    const btn = $(this.pre + "-mute");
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
    this.video.play().then(() => this.setPlaying(true))
      .catch(() => this.setPlaying(false));
  }
  clear() {
    // A failed/empty job load must not keep the previous clip (or its
    // relit overlay) on screen while the path points elsewhere.
    ++this.loadToken;
    clearTimeout(this.timer); this.setPlaying(false);
    this.scrubbing = false;
    this.mode = "none"; this.frames = []; this.frame = 0;
    this.fpsKnown = false;
    this.video.pause(); this.video.removeAttribute("src");
    this.video.load(); // actually unload, not just hide
    this.video.hidden = true;
    this.img.hidden = true; this.overlay.hidden = true;
    $(this.pre + "-empty").hidden = false;
    this.resetReadout();
  }
  async loadSequence(frames, fps) {
    if (!frames || !frames.length) { this.clear(); return; }
    ++this.loadToken;
    clearTimeout(this.timer); this.setPlaying(false);
    this.scrubbing = false; // a drag on the old clip is over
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
  async showFrame(i) {
    if (!this.frames.length) return;
    this.frame = Math.max(0, Math.min(i, this.frames.length - 1));
    const token = this.loadToken, wanted = this.frame;
    const url = await fileUrl(this.frames[wanted]);
    if (token !== this.loadToken || wanted !== this.frame) return;
    this.img.src = url;
    if (!this.scrubbing) this.seek.value = this.frames.length > 1
      ? Math.round(1000 * this.frame / (this.frames.length - 1)) : 0;
    $(this.pre + "-time").textContent =
      `${fmtTime(this.frame / this.fps)} / ` +
      `${fmtTime(this.frames.length / this.fps)} · frame ` +
      `${this.frame + 1}/${this.frames.length}`;
    // The seek slider's raw value is 0-1000; without valuetext a
    // screen reader announces that number, not the time/frame.
    this.seek.setAttribute("aria-valuetext",
      `${fmtTime(this.frame / this.fps)} of ` +
      `${fmtTime(this.frames.length / this.fps)}, frame ` +
      `${this.frame + 1} of ${this.frames.length}`);
    this.onFrame(this.frame);
  }
  syncVideo() {
    if (this.mode !== "video") return;
    const v = this.video;
    if (v.duration && !this.scrubbing)
      this.seek.value = Math.round(1000 * v.currentTime / v.duration);
    const frame = videoFrameAt(v.currentTime, v.duration, this.fps);
    $(this.pre + "-time").textContent =
      `${fmtTime(v.currentTime)} / ${fmtTime(v.duration)} · frame ` +
      (this.fpsKnown ? frame : "~" + frame);
    this.seek.setAttribute("aria-valuetext",
      `${fmtTime(v.currentTime)} of ${fmtTime(v.duration)}, frame ` +
      (this.fpsKnown ? frame : "about " + frame));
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
async function liveRelight() {
  if (!$("rel-live").checked || !$("rel-job").value) return;
  if (relightBusy) { relightQueued = true; return; }
  relightBusy = true;
  const wantedJob = $("rel-job").value, wantedFrame = relPlayer.frame;
  try {
    const r = await api("POST", "/api/relight-frame", {
      job_dir: wantedJob, frame: wantedFrame,
      preview_width: relLightDragging ? 480 : 720,
      settings: sliderSettings() });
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
        relPlayer.overlay.hidden = false;
    } else if (r.path && !stillCurrent) {
      relightQueued = true; // render the frame actually on screen
    }
  } catch (e) { noteLiveRelightError(wantedJob, e.message); }
  relightBusy = false;
  if (relightQueued) { relightQueued = false; liveRelight(); }
}
const relPlayer = new Player("rel", () => liveRelight());
sectionPlayers = { generate: genPlayer, relight: relPlayer };
// Page Visibility (MDN): a hidden/minimised window is not being
// watched, so preview playback pauses there too — the hero video
// already did, but the players kept rendering live-relight frames
// through the engine (throttled timers, still one render a second)
// and playing audio. No auto-resume on return: the note in the
// section status says where it stopped and Play resumes in place.
document.addEventListener("visibilitychange", () => {
  if (document.hidden)
    pauseOffscreenPlayers(null, "the AMVFX window was hidden");
});
// Relight slider value readouts: the sliders alone hid the exact
// azimuth/elevation/intensity being rendered, so matching a look
// across sessions meant guessing. Each range gets a numeric output
// (degrees where the control is an angle), kept in sync on load and
// on every input, including drag-the-light (it dispatches "input").
const RELIGHT_SLIDERS = ["rel-az", "rel-el", "rel-int", "rel-cel",
  "rel-spec", "rel-shadow", "rel-glow", "rel-gobo-strength",
  "rel-gobo-angle", "rel-gobo-scale", "rel-gobo-softness",
  "rel-rays", "rel-rays-falloff", "rel-shadow-tint-strength",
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
 "rel-rays-falloff", "rel-shadow-tint", "rel-shadow-tint-strength",
 "rel-anim", "rel-end-az",
 "rel-end-el", "rel-end-int", "rel-end-color", "rel-easing", "rel-anim-loop",
 "rel-mid", "rel-mid-at", "rel-mid-az", "rel-mid-el", "rel-mid-int",
 "rel-mid-color"].forEach((id) => {
  const queue = () => {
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
function syncLightHandle() {
  const az = Number($("rel-az").value), el = Number($("rel-el").value);
  lightHandle.style.left = (az / 360 * 100) + "%";
  lightHandle.style.top = ((90 - el) / 150 * 100) + "%";
  lightHandle.title =
    `Key light: azimuth ${Math.round(az)}°, elevation ${Math.round(el)}°` +
    " — drag to move it";
  lightHandle.setAttribute("aria-valuetext",
    `azimuth ${Math.round(az)} degrees, elevation ${Math.round(el)} degrees`);
  lightHandle.classList.toggle("selected-light-handle",
    relightSelectedLight === "key");
  renderLightHandles(); // per-light handles for the rest of the rig
}
function setLightFromPointer(e, lightName) {
  const stage = $("rel-stage").getBoundingClientRect();
  const fx = Math.min(1, Math.max(0, (e.clientX - stage.left) / stage.width));
  const fy = Math.min(1, Math.max(0, (e.clientY - stage.top) / stage.height));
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
  relightSelectedLight = "key"; renderLightList();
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
  $("rel-az").value = ((az % 360) + 360) % 360;
  $("rel-el").value = Math.min(90, Math.max(-60, el));
  syncLightHandle();
  $("rel-az").dispatchEvent(new Event("input"));
  $("rel-el").dispatchEvent(new Event("input")); // readout, as above
});
["rel-az", "rel-el"].forEach((id) =>
  $(id).addEventListener("input", syncLightHandle));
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
    "rel-rays", "rel-rays-falloff", "rel-anim", "rel-end-az",
    "rel-end-el", "rel-end-int", "rel-end-color", "rel-easing",
    "rel-anim-loop", "rel-mid", "rel-mid-at", "rel-mid-az",
    "rel-mid-el", "rel-mid-int", "rel-mid-color"]],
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
    if (/^rel-(anim|end|mid|easing)/.test(id)) return "Animation";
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
  applyToolSearch();
}
function applyToolSearch() {
  const input = $("rel-tool-search");
  const query = input ? input.value.trim().toLowerCase() : "";
  document.querySelectorAll(".rel-tabpanel").forEach((panel) => {
    const stage = panel.dataset.stage;
    if (!query) {
      panel.hidden = stage !== currentRelightStage;
      panel.querySelectorAll(".rel-tool-group").forEach((g) => {
        g.hidden = false;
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

// ---- Looks column -------------------------------------------------
function setLooksStatus(text) {
  const el = $("rel-looks-status");
  if (el) el.textContent = text;
}
function lookPresetEntries() {
  const entries = (state.presets || []).map((p) => ({
    id: p.id, label: p.label || p.id, custom: false,
    settings: p.settings || {} }));
  for (const name of state.custom_presets || [])
    entries.push({ id: name, label: name, custom: true,
      settings: (state.custom_preset_settings || {})[name] || {} });
  return entries;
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
  if (!force && host.querySelector("img")) {
    // Rendered preview thumbs stay; just keep the active ring true.
    host.querySelectorAll("button").forEach((b) =>
      b.classList.toggle("active-preset",
        b.dataset.presetId === relightActivePresetId));
    return;
  }
  const entries = lookPresetEntries();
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
    const card = document.createElement("button");
    card.type = "button";
    card.className = "look-card";
    card.dataset.presetId = entry.id;
    if (entry.id === relightActivePresetId)
      card.classList.add("active-preset");
    const chips = document.createElement("span");
    chips.className = "look-chips";
    chips.innerHTML = lookColourChips(entry.settings).map((c) =>
      `<span class="look-chip" style="background:${esc(c)}">` +
      "</span>").join("");
    const name = document.createElement("span");
    name.className = "look-name";
    name.textContent = entry.label;
    const kind = document.createElement("span");
    kind.className = "look-kind";
    kind.textContent = entry.custom ? "Custom" : "Built-in";
    card.append(chips, name, kind);
    card.title = `Apply “${entry.label}” to the sliders + ` +
      "live preview (Render exports it)";
    card.addEventListener("click", () =>
      applyLookPreset(entry.id));
    host.appendChild(card);
  }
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
      x: 0, y: 0, cone_angle: 45, cone_softness: 0.4 },
    { name: "fill", enabled: true, azimuth: 45, elevation: 20,
      distance: 2.4, radius: 3.0, color: "#a8c8ff",
      intensity: 0.55, wrap: 0.6, kind: "point", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4 },
    { name: "rim", enabled: true, azimuth: 180, elevation: 35,
      distance: 2.0, radius: 2.2, color: "#ffffff",
      intensity: 1.1, wrap: 0.15, kind: "rim", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4 },
    { name: "back", enabled: false, azimuth: 180, elevation: 10,
      distance: 2.6, radius: 3.0, color: "#ff88cc",
      intensity: 0.8, wrap: 0.5, kind: "point", x: 0, y: 0,
      cone_angle: 45, cone_softness: 0.4 },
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
  clearTimeout(liveTimer);
  liveTimer = setTimeout(liveRelight, 20);
}
function renderLightList() {
  const host = $("rel-light-list");
  if (!host) return;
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
    label.addEventListener("click", () => {
      relightSelectedLight = light.name;
      renderLightList(); syncLightEditor(); syncLightHandle();
    });
    row.append(eye, chip, label);
    host.appendChild(row);
  }
  syncLightEditor();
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
    relightLights = ensureRelightLights()
      .filter((l) => l.name !== light.name);
    relightSelectedLight = "key";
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
  const title = $("rel-le-title");
  if (title) title.textContent =
    `${light.name} light (${light.kind})` +
    (light.enabled ? "" : " — disabled");
  host.querySelectorAll("[data-light-tab]").forEach((b) => {
    const on = b.dataset.lightTab === relLightEditorTab;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", String(on));
  });
  host.querySelectorAll("[data-light-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.lightPanel !== relLightEditorTab;
  });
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
  const stage = $("rel-stage");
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
      btn.textContent = "☀";
      btn.addEventListener("pointerdown", (e) => {
        e.preventDefault();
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
        relightSelectedLight = light.name;
        renderLightList(); renderLightHandles();
        queueLiveRelight();
      });
      stage.appendChild(btn);
    }
  }
  stage.querySelectorAll(".rel-light-handle-extra")
    .forEach((btn) => {
      const light = lights.find(
        (l) => l.name === btn.dataset.lightName);
      if (!light) return;
      btn.style.left = (light.azimuth / 360 * 100) + "%";
      btn.style.top = ((90 - light.elevation) / 150 * 100) + "%";
      btn.style.background =
        `radial-gradient(circle at 35% 35%, #ffffff, ` +
        `${light.color} 60%, ${light.color})`;
      btn.style.opacity = light.enabled ? "1" : "0.35";
      btn.classList.toggle("selected-light-handle",
        light.name === relightSelectedLight);
      btn.title = `${light.name} light: azimuth ` +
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
    label.addEventListener("click", () => {
      relightSelectedOverlay = overlay.id;
      renderOverlayList();
    });
    row.append(eye, chip, label);
    host.appendChild(row);
  }
  syncOverlayEditor();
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
    relight_settings: null, keyframes: [], ...(extra || {}) });
  return {
    kind: "amvfx-timeline", schema: 1,
    name: (job || "timeline").split(/[\\/]/).filter(Boolean)
      .pop() || "timeline",
    job_dir: job || "", fps: Number(fps) || 24, frames: count,
    width: 0, height: 0, scene_cuts: [],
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
function seekRelPlayer(frame) {
  const target = Math.max(0, Math.floor(Number(frame) || 0));
  if (relPlayer.mode === "sequence")
    relPlayer.showFrame(target);
  else if (relPlayer.mode === "video")
    relPlayer.video.currentTime = target / relPlayer.fps;
  syncTimelinePlayhead(target);
}
function syncTimelinePlayhead(frame) {
  const head = $("rel-timeline-playhead");
  const readout = $("rel-timeline-frame");
  if (!relTimeline || !head) return;
  const current = frame === undefined ? relPlayer.frame : frame;
  const total = Math.max(1, relTimeline.frames || 1);
  head.style.left = `calc(180px + (100% - 180px) * ` +
    `${Math.min(1, Math.max(0, current / total))})`;
  if (readout) readout.textContent =
    `frame ${current + 1}/${total} @ ${relTimeline.fps || 24} fps`;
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
  relTimeline.layers = relTimeline.layers
    .filter((l) => l.id !== layer.id);
  relTimelineSelected =
    (relTimeline.layers[relTimeline.layers.length - 1] || {}).id
    || "";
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
  const ruler = $("rel-timeline-ruler");
  const inspector = $("rel-timeline-inspector");
  if (!tracks || !ruler || !inspector) return;
  const total = relTimeline
    ? Math.max(1, relTimeline.frames || 1) : 1;
  // Ruler ticks: label roughly every tenth of the timeline.
  const step = Math.max(1, Math.round(total / 10));
  let ticks = "";
  for (let f = 0; f < total; f += step)
    ticks += `<span class="tl-tick" style="left:` +
      `${f / total * 100}%">${f + 1}</span>`;
  ruler.innerHTML = ticks;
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
      "data-trim=\"left\" title=\"Trim head\"></span>" +
      `<span class="tl-bar-label">${esc(layer.name)}</span>` +
      "<span class=\"tl-trim tl-trim-right\" " +
      "data-trim=\"right\" title=\"Trim tail\"></span>";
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
      bar.setPointerCapture(e.pointerId);
      const move = (ev) => {
        const delta = Math.round(
          (ev.clientX - startX) / laneWidth * total);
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
      const up = () => {
        bar.removeEventListener("pointermove", move);
        bar.removeEventListener("pointerup", up);
        bar.removeEventListener("pointercancel", up);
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
    "Guide (not rendered)</label>";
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
  if (!r || r.error) {
    timelineStatus("Save failed: " +
      ((r && r.error) || "no reply from the engine"));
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
      { timeline: relTimeline, job_dir: job })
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
    bar.hidden = false;
    for (;;) {
      const poll = await api("GET",
        "/api/job?id=" + encodeURIComponent(started.job_id))
        .catch((e) => ({ error: e.message }));
      if (!poll || poll.error) {
        timelineStatus("Timeline render poll failed: " +
          ((poll && poll.error) || "no reply"));
        return;
      }
      bar.querySelector(".progress-fill").style.width =
        `${poll.percent || 0}%`;
      bar.querySelector(".progress-pct").textContent =
        `${poll.percent || 0}%`;
      bar.querySelector(".progress-stage").textContent =
        poll.stage || "Rendering timeline…";
      bar.setAttribute("aria-valuenow",
        String(poll.percent || 0));
      if (poll.status === "done") {
        const result = poll.result || {};
        timelineStatus(`Timeline rendered: ${result.frames} ` +
          `frame(s) in ${result.out_dir}` +
          ((result.warnings || []).length
            ? ` · ⚠ ${result.warnings.join("; ")}` : ""));
        $("rel-status").textContent =
          `Timeline rendered to ${result.out_dir}.`;
        return;
      }
      if (poll.status === "error" ||
          poll.status === "cancelled") {
        timelineStatus("Timeline render failed: " +
          (poll.error || poll.status));
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 400));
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
  looks.append(looksHead, looksStatus, previews);

  // Centre: persistent toolbar (Live + Render always here),
  // large preview, collapsible scopes, progress/status/result.
  const toolbar = document.createElement("div");
  toolbar.className = "studio-toolbar";
  toolbar.id = "rel-centre-toolbar";
  toolbar.appendChild($("rel-live").closest("label"));
  toolbar.appendChild($("rel-render"));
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
  scopesWrap.innerHTML = "<summary>Scopes (RGB histogram)" +
    "</summary>";
  scopesWrap.appendChild($("rel-scopes"));
  centre.appendChild(scopesWrap);
  scopesToggle.addEventListener("click", () => {
    scopesWrap.open = !scopesWrap.open;
    scopesToggle.setAttribute("aria-pressed",
      String(scopesWrap.open));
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
  tools.append(tabBar, search);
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
    for (const group of RELIGHT_GROUPS[stage]) {
      const details = document.createElement("details");
      details.className = "rel-tool-group";
      details.dataset.relStagePanel = stage;
      details.dataset.relGroup = group;
      details.open = true;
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
    "<label>Azimuth <input type=\"range\" id=\"rel-le-az\" " +
    "min=\"0\" max=\"360\" step=\"1\"></label>" +
    "<label>Elevation <input type=\"range\" id=\"rel-le-el\" " +
    "min=\"-60\" max=\"90\" step=\"1\"></label>" +
    "<label>Distance <input type=\"range\" id=\"rel-le-distance\" " +
    "min=\"0.2\" max=\"6\" step=\"0.05\"></label>" +
    "</div>" +
    "<div data-light-panel=\"colour\" class=\"sliders\" hidden>" +
    "<label>Intensity <input type=\"range\" " +
    "id=\"rel-le-intensity\" min=\"0\" max=\"3\" step=\"0.05\">" +
    "</label>" +
    "<label>Colour <input type=\"color\" id=\"rel-le-color\">" +
    "</label></div>" +
    "<div data-light-panel=\"beam\" class=\"sliders\" hidden>" +
    "<label>Kind <select id=\"rel-le-kind\">" +
    "<option value=\"point\">Point</option>" +
    "<option value=\"spot\">Spot</option>" +
    "<option value=\"rim\">Rim</option></select></label>" +
    "<label>Falloff radius <input type=\"range\" " +
    "id=\"rel-le-radius\" min=\"0.2\" max=\"6\" step=\"0.05\">" +
    "</label>" +
    "<label>Wrap <input type=\"range\" id=\"rel-le-wrap\" " +
    "min=\"0\" max=\"1\" step=\"0.01\"></label>" +
    "<label>Cone angle <input type=\"range\" id=\"rel-le-cone\" " +
    "min=\"1\" max=\"180\" step=\"1\"></label>" +
    "<label>Cone softness <input type=\"range\" " +
    "id=\"rel-le-cone-softness\" min=\"0\" max=\"1\" " +
    "step=\"0.01\"></label></div></div>";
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
    "rel-le-kind": ["kind", String] };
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
    "<input id=\"rel-timeline-name\" " +
    "aria-label=\"Timeline name\" placeholder=\"Timeline name…\">" +
    "<button type=\"button\" id=\"rel-tl-save-library\">" +
    "Save to Library</button>" +
    "<button type=\"button\" id=\"rel-tl-render\" " +
    "class=\"primary\">Render timeline</button>" +
    "</div>" +
    "<div id=\"rel-timeline-body\">" +
    "<div class=\"tl-scroll\">" +
    "<div class=\"tl-ruler-row\"><div class=\"tl-head-spacer\">" +
    "</div><div id=\"rel-timeline-ruler\" " +
    "title=\"Click to seek\"></div></div>" +
    "<div id=\"rel-timeline-tracks\"></div>" +
    "<div id=\"rel-timeline-playhead\"></div></div>" +
    "<div id=\"rel-timeline-inspector\" class=\"row\"></div>" +
    "<div class=\"tl-library\"><b>Library</b> " +
    "<span id=\"rel-timeline-library\"></span></div>" +
    "<p class=\"hint\" id=\"rel-timeline-status\" role=\"status\" " +
    "aria-live=\"polite\"></p></div>";
  grid.after(timeline);
  $("rel-timeline-toggle").addEventListener("click", (e) => {
    const collapsed = timeline.classList.toggle("collapsed");
    e.target.setAttribute("aria-expanded", String(!collapsed));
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
  $("rel-tl-save-library").addEventListener("click",
    saveTimelineToLibrary);
  $("rel-tl-render").addEventListener("click", renderTimelineJob);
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
    if (!active || active.id !== "section-relight") return;
    e.preventDefault();
    splitTimelineLayer();
  });
  // Playhead follows the player frame (sequence + video).
  const playerOnFrame = relPlayer.onFrame;
  relPlayer.onFrame = (frame) => {
    playerOnFrame(frame);
    syncTimelinePlayhead(frame);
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
  for (let i = 0; i < data.length; i += 16)
    for (let c = 0; c < 3; c++) hist[c][data[i + c] >> 2]++;
  ctx.fillStyle = "#000"; ctx.fillRect(0, 0, 480, 90);
  const colours = ["rgba(255,80,80,.8)", "rgba(80,255,120,.8)",
                   "rgba(90,140,255,.8)"];
  const max = Math.max(...hist.flat(), 1);
  hist.forEach((h, c) => {
    ctx.fillStyle = colours[c];
    h.forEach((v, x) => {
      const bh = v / max * 86;
      ctx.fillRect(x * 7.5, 90 - bh, 6, bh);
    });
  });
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
    $("rel-status").textContent =
      `Loaded ${r.count || r.frames.length} frame(s) @ ${r.fps} fps` +
      (r.format ? ` (${r.format.toUpperCase()} sequence)` : "") +
      " — live relight previews the frame on screen.";
    liveRelight();
    onRelightJobLoaded(job, r);
  } else if (r && r.video) {
    // Video-mode job: no sequence on disk; play the per-pass movie.
    await relPlayer.loadVideo(r.video, r.fps);
    $("rel-status").textContent =
      `Loaded per-pass movie (${(r.format || "video").toUpperCase()}` +
      (r.count ? `, ${r.count} frame(s)` : "") + ` @ ${r.fps} fps).`;
    liveRelight();
    onRelightJobLoaded(job, r);
  } else {
    // Empty/missing/EXR-only: clear the previous clip instead of
    // leaving it playing under the new path, and name the fix.
    relPlayer.clear();
    relTimeline = localTimelineFallback(job, 1, 24);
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
      $("gen-status").textContent =
        "Previewing " + path.split(/[\\/]/).pop() +
        " — preflight: " + invalid + (note || "");
    return;
  }
  let r;
  try {
    r = await api("POST", "/api/preflight", {
      input: path, profile: $("gen-profile").value,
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
  } catch (e) { return; }  // preview already shown; Generate re-checks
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
    // A refused probe (e.g. invalid trim) must not paint
    // "preflight OK" over a request Generate would reject.
    $("gen-status").textContent =
      "Previewing " + name + " — preflight: " + r.error + note;
    return;
  }
  if (r && r.errors && r.errors.length) {
    clearSuggestion();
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
    genPlayer.clear();
    $("gen-status").textContent =
      "Pick a clip to preview it here." + note;
    return;
  }
  if (/\.(mp4|mov|mkv|webm|m4v|avi)$/i.test(path)) {
    genPreviewPath = path;
    genPlayer.loadVideo(path);
    $("gen-status").textContent =
      "Previewing " + path.split(/[\\/]/).pop() + "." + note;
    probeGenerateInput(path, note);
  } else if (/\.(png|jpe?g|gif|webp|bmp|tiff?)$/i.test(path)) {
    genPreviewPath = path;
    genPlayer.loadSequence([path], 24);
    $("gen-status").textContent =
      "Previewing " + path.split(/[\\/]/).pop() + "." + note;
    probeGenerateInput(path, note);
  } else {
    // Never leave the previous clip playing under an input it is
    // not: clear it and name what Generate accepts.
    ++genProbeSeq;
    genPreviewPath = null;
    genPlayer.clear();
    $("gen-status").textContent =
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
    "[data-model],[data-prune-model],[data-remove-model],[data-discover]")
    .forEach((b) => { b.disabled = busy; });
  for (const id of ["models-install-lite", "models-install-gpu",
                    "models-refresh"]) {
    const el = $(id); if (el) el.disabled = busy;
  }
}
async function runModelJob(kind, body, onDone) {
  if (modelsBusy) return;
  setModelsBusy(true);
  let result = null;
  let succeeded = false;
  try {
    result = await runJob(kind, body, "models-progress");
    succeeded = true;
  } catch (e) { alert(e.message); }
  finally {
    let refreshError = null;
    try { await refreshStatus(); }
    catch (e) { refreshError = e; }
    syncDiscoverInstalled();
    renderDiscover();
    setModelsBusy(false);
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
function renderModels() {
  const all = state.models || [];
  const q = (($("models-filter") || {}).value || "").toLowerCase();
  const models = q ? all.filter((m) =>
    (m.name + " " + m.pass + " " + m.repo + " " + m.license)
      .toLowerCase().includes(q)) : all;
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
    (q ? ` · showing ${models.length} matching "${q}"` : "") +
    (missingDeps.length
      ? ` · GPU deps missing (${missingDeps.join(", ")}) — GPU generate installs them automatically`
      : " · GPU deps ready") +
    (lastStatusRefreshAt
      ? ` · refreshed ${lastStatusRefreshAt}` : "");
  $("model-list").innerHTML = models.length ? models.map((m) => {
    const action = m.state === "partial" ? "Repair (resume download)"
      : m.installed ? "Reinstall / verify" : "Install";
    return `<div class="card"><div class="ext-head"><h3>${esc(m.name)}</h3>
      <span class="pill ${m.installed ? "on" : ""}">${m.state === "partial" ? "partial download" : m.installed ? (m.completeness_verified ? "installed · verified complete" : "installed") : "not installed"}</span></div>
     <p><b>${esc(m.pass)}</b> · ${esc(m.profile)} · ${esc(m.media)} · ${esc(m.license)}${m.commercial === "non-commercial" ? " · <b>non-commercial weights</b>" : m.commercial === "restricted" ? " · use restrictions apply" : m.commercial === "unknown" ? " · <b>licence not stated — check before commercial use</b>" : ""}</p>
     <p>${esc(m.notes)}</p><p class="hint">${esc(m.repo)}${m.wired ? "" : " · discoverable (not wired yet)"}${fmtSize(m.size_bytes)}${m.detail ? " · " + esc(m.detail) : ""}</p>
     <button${modelsBusy ? " disabled" : ""} data-model="${esc(m.id)}" data-force="${m.installed ? "1" : ""}" aria-label="${action} ${esc(m.name)}">${action}</button>
     ${m.stale_incomplete_bytes ? `<button${modelsBusy ? " disabled" : ""} data-prune-model="${esc(m.id)}" aria-label="Clean up stale partials for ${esc(m.name)}">Clean up stale partials (${fmtSize(m.stale_incomplete_bytes).replace(" · ", "").replace(" on disk", "")})</button>` : ""}
     ${m.state && m.state !== "missing" ? `<button${modelsBusy ? " disabled" : ""} data-remove-model="${esc(m.id)}" data-name="${esc(m.name)}" data-state="${esc(m.state)}" data-size="${Number(m.size_bytes) || 0}" data-linked="${esc(m.linked_target || "")}" aria-label="Remove ${esc(m.name)}">Remove</button>` : ""}</div>`;
  }).join("")
    : "<div class='card'><p>No models match that filter.</p></div>";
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
function renderDiscover() {
  const results = discoverResults;
  const head = discoverQuery
    ? `<div class="card"><p>${results.length} result(s) for ` +
      `"${esc(discoverQuery)}" on Hugging Face.</p></div>` : "";
  $("discover-list").innerHTML = head + (results.length ? results.map((m) =>
    `<div class="card"><div class="ext-head"><h3>${esc(m.repo)}</h3>
      <span class="pill ${m.installed ? "on" : ""}">${m.installed ? "installed" : (m.in_library ? "in library" : "discovered")}</span></div>
     <p>${(Number(m.downloads) || 0).toLocaleString()} downloads · ♥ ${Number(m.likes) || 0}` +
     `${m.license ? " · " + esc(m.license) : " · licence not stated"}${m.commercial === "non-commercial" ? " · <b>non-commercial weights</b>" : m.commercial === "restricted" ? " · use restrictions apply" : m.commercial === "unknown" ? " · <b>check licence before commercial use</b>" : ""}${m.gated ? " · gated" : ""}</p>
     ${m.gated
       ? `<button disabled aria-label="Install ${esc(m.repo)} (gated — accept its licence on Hugging Face first)" title="Accept this model's licence on Hugging Face and sign in first">Gated — accept licence on HF first</button>`
       : m.installed
       ? `<button disabled aria-label="${esc(m.repo)} is installed">Installed</button>`
       : `<button${modelsBusy ? " disabled" : ""} data-discover="${esc(m.repo)}" aria-label="Install ${esc(m.repo)}">Install</button>`}</div>`).join("")
    : discoverQuery
      ? "<div class='card'><p>No models found — try another search.</p></div>"
      : "");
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
$("look-sliders").innerHTML = LOOK_FIELDS.map(([f, lo, hi, v]) =>
  `<label>${f} <span id="look-${f}-v">${v}</span>
   <input type="range" id="look-${f}" min="${lo}" max="${hi}"
     step="0.01" value="${v}"></label>`).join("");
LOOK_FIELDS.forEach(([f]) => $("look-" + f).addEventListener("input",
  (e) => { $("look-" + f + "-v").textContent = e.target.value; }));
function setLookSliders(look) {
  LOOK_FIELDS.forEach(([f]) => {
    if (look[f] === undefined) return;
    $("look-" + f).value = look[f];
    $("look-" + f + "-v").textContent = look[f];
  });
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
  if (announce && had)
    $("stage-status").textContent =
      "Inputs changed — composite again to preview the new setup.";
}
["stage-char", "stage-plate", "stage-frame", "stage-scale",
 "stage-cx", "stage-by", "stage-look", "stage-shadow-opacity",
 "stage-shadow-softness", "stage-rim"].forEach((id) =>
  $(id).addEventListener("input", () => invalidateStageResult(true)));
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
function buildStageTools() {
  const host = $("stage-tools");
  if (!host || host.children.length) return;
  // Backend-true ranges/steps per tool (STAGE_TOOLS mirrors the
  // stage engine): the old uniform -2..2 made e.g. feather 32px
  // or rotation 90 unreachable and opacity >1 meaningless.
  host.innerHTML = STAGE_TOOLS.map((t) =>
    `<label>${t.label} <input type="range" id="stage-x-${t.key}" ` +
    `min="${t.min}" max="${t.max}" step="${t.step}" ` +
    `value="${t.def}"> <output class="slider-value" ` +
    `id="stage-x-${t.key}-value" for="stage-x-${t.key}">` +
    `${t.def}</output></label>`
  ).join("");
  host.querySelectorAll("input").forEach((el) =>
    el.addEventListener("input", () => {
      syncStageToolValue(el.id.slice("stage-x-".length));
      // A stage-tool change invalidates the composite on screen,
      // like every other stage input.
      invalidateStageResult(true);
    }));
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
  // Reset means the stage tools too, not just placement.
  buildStageTools();
  for (const t of STAGE_TOOLS) {
    const el = $("stage-x-" + t.key);
    if (el) el.value = t.def;
    syncStageToolValue(t.key);
  }
  invalidateStageResult(false);
  $("stage-status").textContent =
    "Placement reset: centred, feet at plate bottom, auto scale, " +
    "default shadow/rim, stage tools at defaults, no finish " +
    "look — composite again to preview.";
});
async function runStage(outPath) {
  if (stageBusy) return;
  const nums = readStageNumbers();
  if (nums.error) {
    $("stage-status").textContent = "Error: " + nums.error;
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
    stage_options: collectStageOptions() };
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
    return;
  }
  $("stage-img").src = await fileUrl(r.path) + "&t=" + Date.now();
  if (token !== stageRunToken) return;
  $("stage-img").alt = "Stage composite preview";
  $("stage-img").hidden = false;
  const s = r.plate_sample || {};
  const fi = r.frame_info;
  $("stage-status").textContent =
    (fi ? `Job frame ${fi.frame + 1}/${fi.frame_count} · alpha: ` +
      `${fi.alpha_from || "none (opaque)"} · depth: ` +
      `${fi.depth_from || "none"} · ` : "") +
    `Plate light azimuth ${Math.round(s.azimuth_deg || 0)}° ` +
    `(confidence ${Math.round((s.direction_confidence || 0) * 100)}%) · ` +
    ((r.warnings || []).join(" ") ? (r.warnings.join(" ") + " · ") : "") +
    // A preview lands in the overwritten preview file; only an
    // explicit Save composite path is a kept file. Say which.
    (outPath ? `saved ${r.path}`
             : `preview ${r.path} (Save composite… keeps a copy)`);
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
  $("archive-list").innerHTML = (r.archive || []).map((e) =>
    `<div class="card" style="margin-bottom:12px">${changelogHtml(e)}</div>`
  ).join("");
}
loadChangelog();

// ---- Effects & Colour section (John 2026-12-20) ----
// One shared panel in Generate / Relight / Stage: categorised
// registry (all 153 tools + wheels/curves/qualifier/bloom/
// shadow/cleaning), AE-style stack, DaVinci scopes, presets.
const FX_CONTEXTS = {
  generate: { host: "fx-generate",
    job: () => $("rel-job").value, frame: () => 0 },
  relight: { host: "fx-relight",
    job: () => $("rel-job").value, frame: () => 0 },
  stage: { host: "fx-stage",
    job: () => $("stage-char").value,
    frame: () => Number($("stage-frame").value || 0) },
};
let fxRegistry = null;
let fxPresets = {};
const fxStacks = { generate: [], relight: [], stage: [] };
let fxUid = 0;

function fxDescriptor(id) {
  return (fxRegistry || []).find((e) => e.id === id);
}
function fxDefaultParams(desc) {
  const params = {};
  for (const [name, spec] of Object.entries(desc.params || {})) {
    if (spec.default !== undefined && spec.default !== null)
      params[name] = spec.default;
    else if (name === "value" && spec.min !== undefined)
      params[name] = spec.min;
  }
  return params;
}
function drawScopes(canvas, scopes, mode) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.fillStyle = "#101018"; ctx.fillRect(0, 0, W, H);
  if (!scopes) return;
  const bins = scopes.bins || 64;
  const density = (grid, x0, w, colour) => {
    let max = 1;
    grid.forEach((row) => row.forEach((v) => { max = Math.max(max, v); }));
    ctx.fillStyle = colour;
    grid.forEach((row, y) => row.forEach((v, x) => {
      if (!v) return;
      ctx.globalAlpha = Math.min(1, v / max * 2);
      ctx.fillRect(x0 + x * w / row.length, y * H / bins,
                   Math.ceil(w / row.length), Math.ceil(H / bins));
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
        ctx.fillRect(i * W / bins, H - h, Math.ceil(W / bins), h);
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
    ctx.strokeStyle = "#445"; ctx.beginPath();
    ctx.arc(W / 2, H / 2, H * 0.42, 0, Math.PI * 2); ctx.stroke();
  }
}
function renderFxStack(context) {
  const host = $(FX_CONTEXTS[context].host);
  if (!host) return;
  const list = host.querySelector(".fx-stack");
  list.innerHTML = "";
  fxStacks[context].forEach((entry, idx) => {
    const desc = fxDescriptor(entry.effect_id) || {};
    const row = document.createElement("div");
    row.className = "fx-row";
    row.style.cssText = "border:1px solid var(--border,#444);" +
      "border-radius:8px;padding:6px;margin:4px 0";
    const head = document.createElement("div");
    head.className = "row";
    head.innerHTML =
      `<label class="check"><input type="checkbox" class="fx-on" ` +
      `${entry.enabled ? "checked" : ""}> ${esc(desc.label || entry.effect_id)}</label>` +
      `<span class="pill">${esc(desc.category || "")}</span>` +
      ((desc.needs || []).length
        ? `<span class="pill" title="Pass-aware">needs ${desc.needs.join("+")}</span>` : "") +
      `<button type="button" class="fx-up">↑</button>` +
      `<button type="button" class="fx-down">↓</button>` +
      `<button type="button" class="fx-del">✕</button>`;
    row.appendChild(head);
    const mixRow = document.createElement("label");
    mixRow.innerHTML = `Mix <input type="range" class="fx-mix" ` +
      `min="0" max="1" step="0.01" value="${entry.mix}">`;
    row.appendChild(mixRow);
    for (const [name, spec] of Object.entries(desc.params || {})) {
      if (spec.min === undefined || spec.default === null) continue;
      const lab = document.createElement("label");
      const val = entry.params[name] !== undefined
        ? entry.params[name] : spec.default;
      lab.innerHTML = `${esc(name)} <input type="range" ` +
        `data-param="${esc(name)}" min="${spec.min}" max="${spec.max}" ` +
        `step="${spec.integer ? 1 : 0.01}" value="${val}"> ` +
        `<output>${val}</output>`;
      lab.querySelector("input").addEventListener("input", (e) => {
        entry.params[name] = Number(e.target.value);
        lab.querySelector("output").textContent = e.target.value;
        scheduleFxPreview(context);
      });
      row.appendChild(lab);
    }
    head.querySelector(".fx-on").addEventListener("change", (e) => {
      entry.enabled = e.target.checked; scheduleFxPreview(context);
    });
    mixRow.querySelector(".fx-mix").addEventListener("input", (e) => {
      entry.mix = Number(e.target.value);
      scheduleFxPreview(context);
    });
    head.querySelector(".fx-del").addEventListener("click", () => {
      fxStacks[context].splice(idx, 1);
      renderFxStack(context); scheduleFxPreview(context);
    });
    head.querySelector(".fx-up").addEventListener("click", () => {
      if (idx > 0) {
        [fxStacks[context][idx - 1], fxStacks[context][idx]] =
          [fxStacks[context][idx], fxStacks[context][idx - 1]];
        renderFxStack(context); scheduleFxPreview(context);
      }
    });
    head.querySelector(".fx-down").addEventListener("click", () => {
      const st = fxStacks[context];
      if (idx < st.length - 1) {
        [st[idx + 1], st[idx]] = [st[idx], st[idx + 1]];
        renderFxStack(context); scheduleFxPreview(context);
      }
    });
    list.appendChild(row);
  });
  if (!fxStacks[context].length)
    list.innerHTML = "<p class='hint'>Stack empty — add an effect above.</p>";
}
const fxPreviewTimers = {};
function scheduleFxPreview(context) {
  clearTimeout(fxPreviewTimers[context]);
  fxPreviewTimers[context] = setTimeout(
    () => runFxPreview(context), 250);
}
async function runFxPreview(context) {
  const host = $(FX_CONTEXTS[context].host);
  const status = host.querySelector(".fx-status");
  const job = FX_CONTEXTS[context].job();
  if (!job) {
    status.textContent = "Pick a job folder first — preview " +
      "renders the stack on its frame, pass-aware.";
    return;
  }
  status.textContent = "Rendering stack preview…";
  const r = await api("POST", "/api/effects/apply", {
    job_dir: job, frame: FX_CONTEXTS[context].frame(),
    stack: fxStacks[context] }).catch((e) => ({ error: e.message }));
  if (!r || r.error) {
    status.textContent = "Error: " + ((r && r.error) || "failed");
    return;
  }
  const img = host.querySelector(".fx-img");
  img.src = await fileUrl(r.path) + "&t=" + Date.now();
  img.hidden = false;
  drawScopes(host.querySelector(".fx-scopes"), r.scopes,
             host.querySelector(".fx-scope-mode").value);
  host._fxScopes = r.scopes;
  status.textContent = (r.notes || []).join(" · ") ||
    "Stack preview rendered (pass-aware).";
}
function buildFxPanel(context) {
  const host = $(FX_CONTEXTS[context].host);
  if (!host || host.dataset.built) return;
  host.dataset.built = "1";
  host.innerHTML =
    `<div class="row"><input class="fx-search" placeholder="Search effects…">` +
    `<select class="fx-category"></select>` +
    `<select class="fx-add-select"></select>` +
    `<button type="button" class="fx-add">Add effect</button></div>` +
    `<div class="row"><select class="fx-preset"></select>` +
    `<button type="button" class="fx-preset-load">Load stack preset</button>` +
    `<input class="fx-preset-name" placeholder="Preset name">` +
    `<button type="button" class="fx-preset-save">Save stack</button></div>` +
    `<div class="fx-stack"></div>` +
    `<div class="row"><button type="button" class="fx-preview primary">Preview stack</button>` +
    `<select class="fx-scope-mode"><option>histogram</option>` +
    `<option>waveform</option><option>parade</option>` +
    `<option>vectorscope</option></select></div>` +
    `<canvas class="fx-scopes" width="480" height="140" ` +
    `style="width:100%;max-width:480px;background:#101018;border-radius:8px"></canvas>` +
    `<img class="fx-img result-img" alt="" hidden>` +
    `<p class="hint fx-status" role="status" aria-live="polite"></p>`;
  const catSel = host.querySelector(".fx-category");
  const addSel = host.querySelector(".fx-add-select");
  const fillAdd = () => {
    const q = host.querySelector(".fx-search").value.toLowerCase();
    const cat = catSel.value;
    addSel.innerHTML = "";
    (fxRegistry || [])
      .filter((e) => (!cat || e.category === cat) &&
        (!q || (e.label + " " + e.id).toLowerCase().includes(q)))
      .forEach((e) => {
        const o = document.createElement("option");
        o.value = e.id; o.textContent = `${e.label} (${e.source})`;
        addSel.appendChild(o);
      });
  };
  catSel.innerHTML = "<option value=''>All categories</option>" +
    ["Colour", "Blur/Sharpen", "Glow/Bloom", "Shadow", "Cleaning",
     "Distortion", "Stylize"]
      .map((c) => `<option>${c}</option>`).join("");
  catSel.addEventListener("change", fillAdd);
  host.querySelector(".fx-search").addEventListener("input", fillAdd);
  fillAdd();
  const presetSel = host.querySelector(".fx-preset");
  const fillPresets = () => {
    presetSel.innerHTML = Object.keys(fxPresets)
      .map((n) => `<option>${esc(n)}</option>`).join("");
  };
  fillPresets();
  host.querySelector(".fx-add").addEventListener("click", () => {
    const desc = fxDescriptor(addSel.value);
    if (!desc) return;
    fxStacks[context].push({
      uid: "fx" + (++fxUid), effect_id: desc.id, enabled: true,
      mix: 1, params: fxDefaultParams(desc) });
    renderFxStack(context); scheduleFxPreview(context);
  });
  host.querySelector(".fx-preset-load").addEventListener("click", () => {
    const stack = fxPresets[presetSel.value] || [];
    fxStacks[context] = stack.map((e) => ({
      uid: "fx" + (++fxUid), effect_id: e.effect_id,
      enabled: e.enabled !== false, mix: e.mix ?? 1,
      params: { ...(e.params || {}) } }));
    renderFxStack(context); scheduleFxPreview(context);
  });
  host.querySelector(".fx-preset-save").addEventListener("click",
    async () => {
      const presetName = host.querySelector(".fx-preset-name").value.trim();
      if (!presetName) return;
      const r = await api("POST", "/api/effects/preset",
        { name: presetName, stack: fxStacks[context] })
        .catch((e) => ({ error: e.message }));
      if (r && !r.error) {
        fxPresets[presetName] = fxStacks[context]; fillPresets();
        host.querySelector(".fx-status").textContent =
          `Saved stack preset “${presetName}”.`;
      }
    });
  host.querySelector(".fx-preview").addEventListener("click",
    () => runFxPreview(context));
  host.querySelector(".fx-scope-mode").addEventListener("change",
    (e) => drawScopes(host.querySelector(".fx-scopes"),
                      host._fxScopes, e.target.value));
  renderFxStack(context);
}
async function loadFxRegistry() {
  const r = await api("GET", "/api/effects").catch(() => null);
  if (!r) return;
  fxRegistry = r.effects || [];
  fxPresets = r.presets || {};
  Object.keys(FX_CONTEXTS).forEach(buildFxPanel);
}
loadFxRegistry();

// ---- Stage light XYZ pad ----
function syncStageLightPad() {
  const pad = $("stage-light-pad"), dot = $("stage-light-dot");
  if (!pad || !dot) return;
  const x = Number($("stage-light-x").value);
  const z = Number($("stage-light-z").value);
  dot.style.left = ((x / 1.5) * 0.5 + 0.5) * 100 + "%";
  dot.style.top = (0.5 - (z / 1.5) * 0.5) * 100 + "%";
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
    const fx = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
    const fy = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
    $("stage-light-x").value = ((fx - 0.5) * 3).toFixed(2);
    $("stage-light-z").value = ((0.5 - fy) * 3).toFixed(2);
    $("stage-light-align").value = "";
    syncStageLightPad();
  };
  stageLightPad.addEventListener("pointerdown", (e) => {
    stageLightPad.setPointerCapture(e.pointerId); drag(e);
    const move = (ev) => drag(ev);
    const up = () => {
      stageLightPad.removeEventListener("pointermove", move);
      stageLightPad.removeEventListener("pointerup", up);
    };
    stageLightPad.addEventListener("pointermove", move);
    stageLightPad.addEventListener("pointerup", up);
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
