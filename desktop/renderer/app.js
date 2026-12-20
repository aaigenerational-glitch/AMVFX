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
let state = { settings: {}, presets: [], custom_presets: [], extensions: [] };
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

function goto(section) {
  document.querySelectorAll("#nav-items button").forEach((b) =>
    b.classList.toggle("active", b.dataset.section === section));
  document.querySelectorAll(".section").forEach((s) =>
    s.classList.toggle("active", s.id === "section-" + section));
  // The hero loop is motion nobody is watching off Home: pause the
  // video there (the particle canvas checks the same condition).
  if (typeof syncHeroVideo === "function") syncHeroVideo();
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
  if (typeof renderOutputModule === "function") renderOutputModule();
  if (typeof renderRelightOutputModule === "function")
    renderRelightOutputModule();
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
      state.custom_presets = r.custom_presets; renderPresets();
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
      state.custom_presets = r.custom_presets; renderPresets();
      $("preset-status").textContent =
        `Deleted custom preset “${r.deleted || presetName}”.`;
    }));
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
    state.custom_presets = r.custom_presets; renderPresets();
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
    output_options: collectOutputOptions("gen"),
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
    saveSettings(generateSettingsPatch()).catch((e) => {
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
    $("rel-status").textContent = "Click a preset — that's your clip.";
    await renderThumbs($("rel-previews"), r.preset_previews,
      (p) => renderRelight(p.preset));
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
  return extraRelightSettings(settings);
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
  ["resize_width", "Resize width (0 = source)", "number", 0],
  ["resize_height", "Resize height (0 = source)", "number", 0],
  ["resize_percent", "Resize % (0 = off)", "number", 0],
  ["lock_aspect", "Lock aspect ratio", "check", true],
  ["crop_top", "Crop top", "number", 0],
  ["crop_bottom", "Crop bottom", "number", 0],
  ["crop_left", "Crop left", "number", 0],
  ["crop_right", "Crop right", "number", 0],
  ["jpeg_quality", "JPEG quality", "number", 95],
  ["png_compression", "PNG compression 0-9", "number", 3],
  ["rate_control", "Bitrate encoding", "select", [["crf","CRF quality"],["vbr","VBR, 1 pass"],["cbr","CBR"]]],
  ["bitrate_mbps", "Target bitrate (Mbps)", "number", 15],
  ["max_bitrate_mbps", "Max bitrate Mbps (VBR, 0 = none)", "number", 0],
  ["keyframe_distance", "Key frame distance (0 = auto)", "number", 0],
  ["codec_profile", "Codec profile (blank = auto)", "text", ""],
  ["codec_level", "Codec level (blank = auto)", "text", ""],
  ["hardware_encoding", "Performance / encoding", "select",
    [["software","Software Encoding"],["auto","Hardware Encoding (auto)"],
     ["nvenc","NVIDIA NVENC"],["qsv","Intel Quick Sync"],
     ["videotoolbox","Apple VideoToolbox"],["vaapi","VAAPI"],["amf","AMD AMF"]]],
  ["prores_profile", "ProRes profile 0-5", "number", 3],
  ["starting_frame", "Starting frame #", "number", 0],
  ["skip_existing", "Skip existing frames", "check", false],
  ["exr_depth", "EXR depth", "select", [["half","16-bit half float"],["float","32-bit float"]]],
  ["exr_compression", "EXR compression", "select",
    [["zip","ZIP"],["none","None"],["rle","RLE"],["piz","PIZ"]]],
];
function buildFormatOptions(prefix) {
  const host = $(prefix + "-format-options");
  if (!host || host.children.length) return;
  host.innerHTML = FORMAT_OPTION_FIELDS.map(([key, label, kind, def]) => {
    const id = `${prefix}-fo-${key}`;
    if (kind === "select")
      return `<label>${label} <select id="${id}">` +
        def.map(([v, t]) => `<option value="${v}">${t}</option>`).join("") +
        "</select></label>";
    if (kind === "check")
      return `<label class="check"><input type="checkbox" id="${id}"` +
        (def ? " checked" : "") + `> ${label}</label>`;
    return `<label>${label} <input type="${kind}" id="${id}" value="${def}"></label>`;
  }).join("");
}
function collectOutputOptions(prefix) {
  buildFormatOptions(prefix);
  const out = {};
  for (const [key, , kind] of FORMAT_OPTION_FIELDS) {
    const el = $(`${prefix}-fo-${key}`);
    if (!el) continue;
    if (kind === "check") out[key] = el.checked;
    else if (key === "depth" || key.endsWith("_width") ||
             key.endsWith("_height") || key.startsWith("crop_") ||
             ["jpeg_quality","png_compression","keyframe_distance",
              "prores_profile","starting_frame"].includes(key))
      out[key] = Number(el.value) || 0;
    else if (["resize_percent","bitrate_mbps","max_bitrate_mbps"]
             .includes(key)) out[key] = Number(el.value) || 0;
    else if (key === "premultiplied") out[key] = el.value === "true";
    else out[key] = el.value;
  }
  return out;
}
buildFormatOptions("gen"); buildFormatOptions("rel");
$("gen-input").addEventListener("input", enforceFormatForInput);
$("gen-input").addEventListener("change", enforceFormatForInput);
enforceFormatForInput();
// Still/image-model input forces PNG sequence (John's rule): a
// still has no movie to encode, and image models generate
// frame by frame.
function enforceFormatForInput() {
  const input = ($("gen-input") ? $("gen-input").value : "").trim();
  const isVideo = /\.(mp4|mov|mkv|webm|avi|m4v)$/i.test(input);
  const mode = $("gen-output-mode");
  const videoOpt = [...mode.options].find((o) => o.value === "video");
  if (videoOpt) videoOpt.disabled = !!input && !isVideo;
  if (input && !isVideo && mode.value === "video") mode.value = "sequence";
  $("gen-format-force").textContent = input && !isVideo
    ? "Still image / image-model input: Format forced to PNG " +
      "Sequence (frame-by-frame; there is no movie to encode)."
    : "";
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
 "rel-crf"].forEach((id) =>
  $(id).addEventListener("change", () => {
    const crf = $("rel-crf").value;
    if (!isWholeCrf(crf)) {
      $("rel-status").textContent =
        "Quality (CRF) must be a whole number 0-51 — " +
        "that change was not saved.";
      return;
    }
    saveSettings({
      relight_output_mode: $("rel-output-mode").value,
      relight_image_format: $("rel-imgfmt").value,
      relight_video_container: $("rel-container").value,
      relight_video_codec: $("rel-codec").value,
      relight_video_crf: Number(crf) }).catch((e) => {
      $("rel-status").textContent =
        "Could not save Relight output settings: " + e.message;
    });
  }));
// Clicking a preset must move the sliders to that preset, or the
// next slider touch snaps back to the pre-preset look and the
// preset appears not to have applied.
function applyPresetToSliders(presetId) {
  const found = (state.presets || []).find((p) => p.id === presetId);
  if (!found || !found.settings) return false;
  const st = found.settings;
  const key = (st.lights || []).find((l) => l.name === "key") || {};
  const set = (id, v) => { if (v !== undefined && $(id)) $(id).value = v; };
  set("rel-az", key.azimuth); set("rel-el", key.elevation);
  set("rel-int", key.intensity); set("rel-color", key.color);
  set("rel-cel", st.cel_steps); set("rel-spec", st.specular_strength);
  set("rel-shadow", st.shadow_strength); set("rel-glow", st.glow_strength);
  set("rel-style", st.style); set("rel-gobo", st.gobo_pattern);
  set("rel-gobo-strength", st.gobo_strength);
  set("rel-gobo-angle", st.gobo_angle); set("rel-gobo-scale", st.gobo_scale);
  set("rel-gobo-softness", st.gobo_softness);
  set("rel-rays", st.god_rays_strength);
  set("rel-rays-falloff", st.god_rays_falloff);
  set("rel-shadow-tint", st.shadow_tint);
  set("rel-shadow-tint-strength", st.shadow_tint_strength);
  if (typeof syncLightHandle === "function") syncLightHandle();
  document.querySelectorAll("#rel-previews button").forEach((b) =>
    b.classList.toggle("active-preset",
      b.textContent.toLowerCase().includes(
        (found.label || "").toLowerCase())));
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
  $("rel-status").textContent = "Exporting character plate…";
  const r = await api("POST", "/api/character-plate",
    { job_dir: job,
      premultiplied: $("rel-plate-premult").checked })
    .catch((e) => ({ error: e.message }));
  $("rel-status").textContent = r.error ? "Error: " + r.error
    : `Character plate: ${r.frames} frame(s) in ${r.out_dir} ` +
      `(passes: ${r.passes.join(", ")}) — load it in Stage & Looks.`;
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
    state.custom_presets = r.custom_presets; renderPresets();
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
// Relight slider value readouts: the sliders alone hid the exact
// azimuth/elevation/intensity being rendered, so matching a look
// across sessions meant guessing. Each range gets a numeric output
// (degrees where the control is an angle), kept in sync on load and
// on every input, including drag-the-light (it dispatches "input").
const RELIGHT_SLIDERS = ["rel-az", "rel-el", "rel-int", "rel-cel",
  "rel-spec", "rel-shadow", "rel-glow", "rel-end-az", "rel-end-el",
  "rel-end-int", "rel-mid-at", "rel-mid-az", "rel-mid-el",
  "rel-mid-int"];
function syncSliderValue(id) {
  const input = $(id), out = $(id + "-value");
  if (!input || !out) return;
  const deg = /-(az|el)$/.test(id);
  out.textContent = deg ? Math.round(Number(input.value)) + "\u00b0"
    : String(Number(input.value));
}
RELIGHT_SLIDERS.forEach((id) => {
  syncSliderValue(id);
  $(id).addEventListener("input", () => syncSliderValue(id));
});

let liveTimer = null;
["rel-az", "rel-el", "rel-int", "rel-color", "rel-cel", "rel-spec",
 "rel-shadow", "rel-glow", "rel-style", "rel-anim", "rel-end-az",
 "rel-end-el", "rel-end-int", "rel-end-color", "rel-easing", "rel-anim-loop",
 "rel-mid", "rel-mid-at", "rel-mid-az", "rel-mid-el", "rel-mid-int",
 "rel-mid-color"].forEach((id) =>
  $(id).addEventListener("input", () => {
    clearTimeout(liveTimer); liveTimer = setTimeout(liveRelight, 20);
  }));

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
}
function setLightFromPointer(e) {
  const stage = $("rel-stage").getBoundingClientRect();
  const fx = Math.min(1, Math.max(0, (e.clientX - stage.left) / stage.width));
  const fy = Math.min(1, Math.max(0, (e.clientY - stage.top) / stage.height));
  $("rel-az").value = Math.round(fx * 360);
  $("rel-el").value = Math.round(90 - fy * 150);
  syncLightHandle();
  // Both sliders changed: dispatching only azimuth left the
  // elevation readout (and any elevation listener) showing the
  // pre-drag value while the render used the new one.
  $("rel-az").dispatchEvent(new Event("input")); // debounced live relight
  $("rel-el").dispatchEvent(new Event("input"));
}
lightHandle.addEventListener("pointerdown", (e) => {
  e.preventDefault();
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


// MBL-style relight layout: move existing nodes (ids/listeners
// preserved) into looks | preview | tools + bottom chain.
const RELIGHT_STAGES = [
  ["subject", "Subject", ["rel-alpha-bypass", "rel-plate-btn"]],
  ["light", "Light", ["rel-az", "rel-el", "rel-int", "rel-color",
    "rel-gobo", "rel-gobo-strength", "rel-gobo-angle",
    "rel-gobo-scale", "rel-gobo-softness", "rel-gobo-image",
    "rel-rays", "rel-rays-falloff"]],
  ["matte", "Matte", ["rel-cel", "rel-spec", "rel-shadow",
    "rel-shadow-tint", "rel-shadow-tint-strength"]],
  ["lens", "Lens", ["rel-glow"]],
  ["camera", "Camera", ["rel-anim", "rel-end-az", "rel-end-el",
    "rel-end-int", "rel-end-color", "rel-easing", "rel-anim-loop",
    "rel-mid", "rel-mid-at", "rel-mid-az", "rel-mid-el",
    "rel-mid-int", "rel-mid-color"]],
  ["post", "Post", ["rel-style", "rel-output-mode", "rel-imgfmt",
    "rel-container", "rel-codec", "rel-crf", "rel-also-exr"]],
];
function buildMblLayout() {
  const panel = document.querySelector("#section-relight .panel");
  if (!panel || panel.querySelector(".mbl-grid")) return;
  const grid = document.createElement("div");
  grid.className = "mbl-grid";
  const looks = document.createElement("div");
  looks.className = "mbl-looks";
  looks.innerHTML = "<h3>Looks</h3>";
  const centre = document.createElement("div");
  centre.className = "mbl-centre";
  const tools = document.createElement("div");
  tools.className = "mbl-tools";
  tools.innerHTML = "<h3>Tools</h3>";
  const previews = $("rel-previews");
  const player = $("rel-player");
  panel.insertBefore(grid, previews);
  grid.append(looks, centre, tools);
  looks.appendChild(previews);
  centre.appendChild(player);
  const scopes = $("rel-scopes");
  centre.appendChild(scopes);
  // Tools: every slider/control block after the player moves right,
  // except status/progress/result which stay full-width below.
  [...panel.children].forEach((el) => {
    if (el === grid || el.id === "rel-status" ||
        el.id === "rel-progress" || el.id === "rel-result" ||
        el.id === "rel-om-hint") return;
    if (el.querySelector && el.querySelector("#rel-job")) return;
    tools.appendChild(el);
  });
  // Bottom chain: stage buttons filter the tools grid.
  const chain = document.createElement("div");
  chain.className = "mbl-chain";
  chain.setAttribute("role", "tablist");
  chain.setAttribute("aria-label", "Relight tool chain");
  RELIGHT_STAGES.forEach(([id, label], i) => {
    if (i) {
      const arrow = document.createElement("span");
      arrow.className = "chain-arrow"; arrow.textContent = "›";
      chain.appendChild(arrow);
    }
    const b = document.createElement("button");
    b.type = "button"; b.textContent = label;
    b.dataset.stage = id; b.setAttribute("role", "tab");
    b.addEventListener("click", () => selectRelightStage(id));
    chain.appendChild(b);
  });
  const all = document.createElement("button");
  all.type = "button"; all.textContent = "All tools";
  all.dataset.stage = "all";
  all.addEventListener("click", () => selectRelightStage("all"));
  chain.appendChild(all);
  grid.after(chain);
  selectRelightStage("all");
}
function selectRelightStage(stage) {
  document.querySelectorAll(".mbl-chain button").forEach((b) =>
    b.classList.toggle("on", b.dataset.stage === stage));
  if (stage === "all") {
    document.querySelectorAll(".mbl-tools > *").forEach(
      (el) => { el.hidden = false; });
    return;
  }
  const ids = (RELIGHT_STAGES.find(([id]) => id === stage) || [])[2] || [];
  document.querySelectorAll(".mbl-tools > *").forEach((el) => {
    const hit = ids.some((id) =>
      el.id === id || (el.querySelector && el.querySelector("#" + id)));
    el.hidden = !hit;
  });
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
(async () => {
  const sel = $("gen-pass-tool");
  if (!sel) return;
  const r = await api("GET", "/api/pass-tools").catch(() => null);
  if (r && r.tools) sel.innerHTML = r.tools.map((t) =>
    `<option value="${t.id}">${t.label}</option>`).join("");
})();
$("gen-pass-tool-run").addEventListener("click", async () => {
  const job = ($("rel-job").value || "").trim();
  if (!job) { $("gen-status").textContent =
    "Pick a job folder in Relight first — pass tools run on its passes.";
    return; }
  const r = await api("POST", "/api/pass-tool",
    { job_dir: job, pass: $("gen-pass-tool-pass").value,
      op: $("gen-pass-tool").value }).catch((e) => ({ error: e.message }));
  $("gen-status").textContent = r.error ? "Error: " + r.error
    : `Pass tool ${r.op} on ${r.pass}: ${r.frames} frame(s) in ${r.out_dir}`;
});

// Extra relight tools (post chain + engine controls that had no
// desktop UI): registry-built sliders, all live-preview wired.
const RELIGHT_EXTRA_TOOLS = [{"key": "saturation", "label": "saturation", "def": 1.0, "min": 0, "max": 3}, {"key": "vibrance", "label": "vibrance", "def": 0.0, "min": -1, "max": 1}, {"key": "temperature", "label": "temperature", "def": 0.0, "min": -1, "max": 1}, {"key": "tint", "label": "tint", "def": 0.0, "min": -1, "max": 1}, {"key": "highlights", "label": "highlights", "def": 0.0, "min": -1, "max": 1}, {"key": "shadows_lift", "label": "shadows lift", "def": 0.0, "min": -1, "max": 1}, {"key": "whites", "label": "whites", "def": 0.0, "min": -1, "max": 1}, {"key": "blacks", "label": "blacks", "def": 0.0, "min": -1, "max": 1}, {"key": "gamma", "label": "gamma", "def": 1.0, "min": 0.2, "max": 3}, {"key": "lift", "label": "lift", "def": 0.0, "min": -0.5, "max": 0.5}, {"key": "gain", "label": "gain", "def": 1.0, "min": 0, "max": 3}, {"key": "hue_shift", "label": "hue shift", "def": 0.0, "min": -180, "max": 180}, {"key": "split_shadow_strength", "label": "split shadow strength", "def": 0.0, "min": 0, "max": 1}, {"key": "split_highlight_strength", "label": "split highlight strength", "def": 0.0, "min": 0, "max": 1}, {"key": "vignette_strength", "label": "vignette strength", "def": 0.0, "min": 0, "max": 1}, {"key": "vignette_size", "label": "vignette size", "def": 0.7, "min": 0.1, "max": 1.5}, {"key": "grain_amount", "label": "grain amount", "def": 0.0, "min": 0, "max": 1}, {"key": "sharpen", "label": "sharpen", "def": 0.0, "min": 0, "max": 2}, {"key": "blur_amount", "label": "blur amount", "def": 0.0, "min": 0, "max": 1}, {"key": "chromatic_aberration", "label": "chromatic aberration", "def": 0.0, "min": 0, "max": 1}, {"key": "halation", "label": "halation", "def": 0.0, "min": 0, "max": 1}, {"key": "diffusion", "label": "diffusion", "def": 0.0, "min": 0, "max": 1}, {"key": "depth_blur", "label": "depth blur", "def": 0.0, "min": 0, "max": 1}, {"key": "focal_depth", "label": "focal depth", "def": 0.7, "min": 0, "max": 1}, {"key": "light_wrap", "label": "light wrap", "def": 0.0, "min": 0, "max": 1}, {"key": "edge_glow", "label": "edge glow", "def": 0.0, "min": 0, "max": 2}, {"key": "outline_strength", "label": "outline strength", "def": 0.0, "min": 0, "max": 1}, {"key": "posterize_mix", "label": "posterize mix", "def": 0.0, "min": 0, "max": 1}, {"key": "duotone_strength", "label": "duotone strength", "def": 0.0, "min": 0, "max": 1}, {"key": "sepia", "label": "sepia", "def": 0.0, "min": 0, "max": 1}, {"key": "bleach_bypass", "label": "bleach bypass", "def": 0.0, "min": 0, "max": 1}, {"key": "clarity", "label": "clarity", "def": 0.0, "min": -1, "max": 1}, {"key": "dehaze", "label": "dehaze", "def": 0.0, "min": 0, "max": 1}, {"key": "teal_orange", "label": "teal orange", "def": 0.0, "min": 0, "max": 1}, {"key": "cross_process", "label": "cross process", "def": 0.0, "min": 0, "max": 1}, {"key": "exposure", "label": "Exposure", "def": 1, "min": 0, "max": 3}, {"key": "ambient_intensity", "label": "Ambient intensity", "def": 0.22, "min": 0, "max": 1}, {"key": "cel_softness", "label": "Cel softness", "def": 0.25, "min": 0, "max": 1}, {"key": "normal_strength", "label": "Normal strength", "def": 1, "min": 0, "max": 2}, {"key": "diffuse_mix", "label": "Diffuse mix (basecolor)", "def": 1, "min": 0, "max": 1}, {"key": "roughness_scale", "label": "Roughness scale", "def": 1, "min": 0, "max": 2}, {"key": "metallic_scale", "label": "Metallic scale", "def": 1, "min": 0, "max": 2}, {"key": "ao_strength", "label": "AO strength", "def": 0.85, "min": 0, "max": 1}, {"key": "rim_strength", "label": "Rim strength", "def": 0.35, "min": 0, "max": 2}, {"key": "rim_power", "label": "Rim power", "def": 3, "min": 0, "max": 8}, {"key": "depth_strength", "label": "Depth relief", "def": 1, "min": 0, "max": 2}, {"key": "depth_black", "label": "Depth black point", "def": 0, "min": 0, "max": 1}, {"key": "depth_white", "label": "Depth white point", "def": 1, "min": 0, "max": 1}, {"key": "depth_gamma", "label": "Depth gamma", "def": 1, "min": 0.2, "max": 3}, {"key": "fog_strength", "label": "Fog strength", "def": 0, "min": 0, "max": 1}, {"key": "lineart_preserve", "label": "Line-art preserve", "def": 0.8, "min": 0, "max": 1}, {"key": "glow_threshold", "label": "Glow threshold", "def": 0.6, "min": 0, "max": 1}, {"key": "fill_intensity", "label": "Fill intensity", "def": 0.55, "min": 0, "max": 3}, {"key": "rim_intensity", "label": "Rim light intensity", "def": 1.1, "min": 0, "max": 3}, {"key": "back_intensity", "label": "Back intensity", "def": 0.8, "min": 0, "max": 3}, {"key": "key_distance", "label": "Key distance", "def": 2.2, "min": 0.2, "max": 6}, {"key": "key_radius", "label": "Key falloff radius", "def": 2.5, "min": 0.2, "max": 6}, {"key": "key_wrap", "label": "Key wrap", "def": 0.35, "min": 0, "max": 1}, {"key": "ambient_color", "label": "Ambient colour", "def": "#8899bb", "color": true}, {"key": "fog_color", "label": "Fog colour", "def": "#1a2030", "color": true}, {"key": "fill_color", "label": "Fill colour", "def": "#a8c8ff", "color": true}, {"key": "rim_color", "label": "Rim colour", "def": "#ffffff", "color": true}, {"key": "back_color", "label": "Back colour", "def": "#ff88cc", "color": true}];
function buildRelightExtraTools() {
  const host = document.querySelector(".mbl-tools");
  if (!host || $("rel-extra-tools")) return;
  const wrap = document.createElement("div");
  wrap.id = "rel-extra-tools"; wrap.className = "sliders";
  wrap.innerHTML = RELIGHT_EXTRA_TOOLS.map((t) => t.color
    ? `<label>${t.label} <input type="color" id="rel-x-${t.key}" value="${t.def}"></label>`
    : `<label>${t.label} <input type="range" id="rel-x-${t.key}" min="${t.min}" max="${t.max}" step="0.01" value="${t.def}"></label>`
  ).join("");
  host.appendChild(wrap);
  wrap.querySelectorAll("input").forEach((el) =>
    el.addEventListener("input", () => {
      clearTimeout(liveTimer); liveTimer = setTimeout(liveRelight, 20);
    }));
}
function extraRelightSettings(settings) {
  for (const t of RELIGHT_EXTRA_TOOLS) {
    const el = $("rel-x-" + t.key);
    if (!el) continue;
    const v = t.color ? el.value : Number(el.value);
    if (t.key.startsWith("fill_") || t.key.startsWith("rim_") &&
        t.key !== "rim_strength" && t.key !== "rim_power" ||
        t.key.startsWith("back_")) {
      const [name, field] = t.key.split(/_(.+)/);
      settings[name] = settings[name] || {};
      settings[name][field] = v;
      if (name === "back" && field === "intensity" && v > 0)
        settings.back.enabled = true;
    } else if (t.key.startsWith("key_")) {
      settings.key[t.key.slice(4)] = v;
    } else settings[t.key] = v;
  }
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
  lastLiveRelightError = "";
  if (!job) { relPlayer.clear(); return; }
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
  if (r && r.frames && r.frames.length) {
    await relPlayer.loadSequence(r.frames, r.fps);
    $("rel-status").textContent =
      `Loaded ${r.count || r.frames.length} frame(s) @ ${r.fps} fps` +
      (r.format ? ` (${r.format.toUpperCase()} sequence)` : "") +
      " — live relight previews the frame on screen.";
    liveRelight();
  } else if (r && r.video) {
    // Video-mode job: no sequence on disk; play the per-pass movie.
    await relPlayer.loadVideo(r.video, r.fps);
    $("rel-status").textContent =
      `Loaded per-pass movie (${(r.format || "video").toUpperCase()}` +
      (r.count ? `, ${r.count} frame(s)` : "") + ` @ ${r.fps} fps).`;
    liveRelight();
  } else {
    // Empty/missing/EXR-only: clear the previous clip instead of
    // leaving it playing under the new path, and name the fix.
    relPlayer.clear();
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
  const invalid = range.error ||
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
  if (path) { $("gen-input").value = path; previewChosenClip(path); }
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

const STAGE_TOOLS = [{"key": "opacity", "label": "opacity", "def": 1.0, "min": 0, "max": 3}, {"key": "scale_x", "label": "scale x", "def": 1.0, "min": 0, "max": 3}, {"key": "scale_y", "label": "scale y", "def": 1.0, "min": 0, "max": 3}, {"key": "rotation_deg", "label": "rotation deg", "def": 0.0, "min": -2, "max": 2}, {"key": "flip_horizontal", "label": "flip horizontal", "def": 0.0, "min": -2, "max": 2}, {"key": "feather", "label": "feather", "def": 0.0, "min": -2, "max": 2}, {"key": "erode_alpha", "label": "erode alpha", "def": 0.0, "min": -2, "max": 2}, {"key": "dilate_alpha", "label": "dilate alpha", "def": 0.0, "min": -2, "max": 2}, {"key": "outline_width", "label": "outline width", "def": 0.0, "min": -2, "max": 2}, {"key": "outline_strength", "label": "outline strength", "def": 0.0, "min": -2, "max": 2}, {"key": "glow_strength", "label": "glow strength", "def": 0.0, "min": -2, "max": 2}, {"key": "shadow_offset_x", "label": "shadow offset x", "def": 0.0, "min": -2, "max": 2}, {"key": "shadow_offset_y", "label": "shadow offset y", "def": 0.0, "min": -2, "max": 2}, {"key": "shadow_blur_extra", "label": "shadow blur extra", "def": 0.0, "min": -2, "max": 2}, {"key": "shadow_color_mix", "label": "shadow color mix", "def": 0.0, "min": -2, "max": 2}, {"key": "contact_radius", "label": "contact radius", "def": 0.0, "min": -2, "max": 2}, {"key": "reflection_opacity", "label": "reflection opacity", "def": 0.0, "min": -2, "max": 2}, {"key": "reflection_blur", "label": "reflection blur", "def": 0.0, "min": -2, "max": 2}, {"key": "reflection_offset", "label": "reflection offset", "def": 0.0, "min": -2, "max": 2}, {"key": "color_match", "label": "color match", "def": 0.0, "min": -2, "max": 2}, {"key": "temperature_match", "label": "temperature match", "def": 0.0, "min": -2, "max": 2}, {"key": "brightness_match", "label": "brightness match", "def": 0.0, "min": -2, "max": 2}, {"key": "contrast_match", "label": "contrast match", "def": 0.0, "min": -2, "max": 2}, {"key": "saturation_match", "label": "saturation match", "def": 0.0, "min": -2, "max": 2}, {"key": "fog_strength", "label": "fog strength", "def": 0.0, "min": -2, "max": 2}, {"key": "depth_blur", "label": "depth blur", "def": 0.0, "min": -2, "max": 2}, {"key": "rim_width", "label": "rim width", "def": 0.0, "min": -2, "max": 2}, {"key": "rim_color_mix", "label": "rim color mix", "def": 0.0, "min": -2, "max": 2}, {"key": "light_wrap", "label": "light wrap", "def": 0.0, "min": -2, "max": 2}, {"key": "ambient_occlusion", "label": "ambient occlusion", "def": 0.0, "min": -2, "max": 2}, {"key": "ground_darkening", "label": "ground darkening", "def": 0.0, "min": -2, "max": 2}, {"key": "backdrop_blur", "label": "backdrop blur", "def": 0.0, "min": -2, "max": 2}, {"key": "backdrop_dim", "label": "backdrop dim", "def": 0.0, "min": -2, "max": 2}, {"key": "backdrop_saturation", "label": "backdrop saturation", "def": 1.0, "min": 0, "max": 3}, {"key": "character_saturation", "label": "character saturation", "def": 1.0, "min": 0, "max": 3}, {"key": "character_brightness", "label": "character brightness", "def": 0.0, "min": -2, "max": 2}, {"key": "character_contrast", "label": "character contrast", "def": 1.0, "min": 0, "max": 3}, {"key": "character_temperature", "label": "character temperature", "def": 0.0, "min": -2, "max": 2}, {"key": "character_sharpen", "label": "character sharpen", "def": 0.0, "min": -2, "max": 2}, {"key": "character_blur", "label": "character blur", "def": 0.0, "min": -2, "max": 2}, {"key": "grain_match", "label": "grain match", "def": 0.0, "min": -2, "max": 2}, {"key": "vignette", "label": "vignette", "def": 0.0, "min": -2, "max": 2}, {"key": "blend_screen", "label": "blend screen", "def": 0.0, "min": -2, "max": 2}, {"key": "blend_multiply", "label": "blend multiply", "def": 0.0, "min": -2, "max": 2}, {"key": "blend_overlay", "label": "blend overlay", "def": 0.0, "min": -2, "max": 2}];
function buildStageTools() {
  const host = $("stage-tools");
  if (!host || host.children.length) return;
  host.innerHTML = STAGE_TOOLS.map((t) =>
    `<label>${t.label} <input type="range" id="stage-x-${t.key}" min="${t.min}" max="${t.max}" step="0.01" value="${t.def}"></label>`
  ).join("");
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
  invalidateStageResult(false);
  $("stage-status").textContent =
    "Placement reset: centred, feet at plate bottom, auto scale, " +
    "default shadow/rim, no finish look — composite again to preview.";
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
