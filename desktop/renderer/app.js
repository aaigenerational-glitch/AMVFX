// AMVFX desktop renderer. Talks to the Python sidecar via preload IPC;
// falls back to fetch() when opened in a plain browser for preview.
"use strict";
const $ = (id) => document.getElementById(id);
let state = { settings: {}, presets: [], custom_presets: [], extensions: [] };
let apiPort = null;
let countdownTimer = null;

async function api(method, route, body) {
  if (window.amvfx) return window.amvfx.api(method, route, body);
  const res = await fetch(route, {
    method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  return res.json();
}
async function runJob(kind, body, barId) {
  const bar = $(barId);
  const fill = bar.querySelector(".progress-fill");
  const stage = bar.querySelector(".progress-stage");
  const pct = bar.querySelector(".progress-pct");
  bar.hidden = false;
  bar.classList.remove("done", "error");
  const set = (percent, text) => {
    fill.style.width = percent + "%";
    pct.textContent = percent + "%";
    if (text) stage.textContent = text;
  };
  set(2, "Starting…");
  const started = await api("POST", "/api/job/start", { kind, ...body });
  if (started.error) { bar.classList.add("error"); throw new Error(started.error); }
  for (;;) {
    await new Promise((r) => setTimeout(r, 350));
    const job = await api("GET", "/api/job?id=" + started.job_id);
    if (job.error && !job.status) { bar.classList.add("error"); throw new Error(job.error); }
    set(job.percent, job.stage);
    if (job.status === "done") {
      bar.classList.add("done"); set(100, "Done");
      setTimeout(() => { bar.hidden = true; }, 1600);
      return job.result;
    }
    if (job.status === "error") {
      bar.classList.add("error");
      throw new Error(job.error || "job failed");
    }
  }
}
async function fileUrl(path) {
  if (!apiPort && window.amvfx) apiPort = await window.amvfx.apiPort();
  const base = apiPort ? `http://127.0.0.1:${apiPort}` : "";
  return `${base}/file?path=${encodeURIComponent(path)}`;
}

function goto(section) {
  document.querySelectorAll("#nav-items button").forEach((b) =>
    b.classList.toggle("active", b.dataset.section === section));
  document.querySelectorAll(".section").forEach((s) =>
    s.classList.toggle("active", s.id === "section-" + section));
}
document.querySelectorAll("#nav-items button").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.section)));
document.querySelectorAll("[data-goto]").forEach((b) =>
  b.addEventListener("click", () => goto(b.dataset.goto)));

const THEME_ACCENTS = {
  midnight: ["#ff2e63", "#08d9d6"], sakura: ["#ff7eb6", "#ffd166"],
  neon: ["#00e5ff", "#ff2e63"], mono: ["#f4f1ff", "#8a8a8a"],
  sunset: ["#ff7b00", "#ff2e63"], forest: ["#2ee66b", "#08d9d6"],
};
const reducedMotionQuery =
  matchMedia("(prefers-reduced-motion: reduce)");
function motionReduced(s) {
  if (!s.animations) return true;
  if (s.motion === "reduced") return true;
  if (s.motion === "full") return false;
  return reducedMotionQuery.matches; // "system" (default)
}
function applySettings(s) {
  document.body.dataset.theme = s.theme || "midnight";
  document.body.dataset.density = s.density || "comfortable";
  document.body.classList.toggle("no-anim", motionReduced(s));
  document.documentElement.style.setProperty("--accent", s.accent || "#ff2e63");
  document.documentElement.style.setProperty("--accent2", s.accent2 || "#08d9d6");
  $("app").className = "nav-" + (s.nav_layout || "vertical");
  $("set-accent").value = s.accent || "#ff2e63";
  $("set-accent2").value = s.accent2 || "#08d9d6";
  $("set-animations").checked = !!s.animations;
  $("set-motion").value = s.motion || "system";
  $("set-hero").value = s.hero_media || "";
  $("upd-auto").checked = !!s.auto_update;
  $("upd-interval").value = s.update_interval_hours || 24;
  $("upd-countdown").value = s.update_countdown_seconds ?? 60;
  if (s.last_job_dir) $("rel-job").value = s.last_job_dir;
  if (s.profile) $("gen-profile").value = s.profile;
  showHeroMedia(s.hero_media);
}

async function showHeroMedia(path) {
  const img = $("hero-media"), vid = $("hero-video");
  img.hidden = vid.hidden = true;
  if (!path) return;
  const url = await fileUrl(path);
  if (/\.(mp4|webm|mov)$/i.test(path)) { vid.src = url; vid.hidden = false; }
  else { img.src = url; img.hidden = false; }
}

async function saveSettings(patch) {
  state.settings = { ...state.settings, ...patch };
  const r = await api("POST", "/api/settings", state.settings);
  state.settings = r.settings;
  applySettings(state.settings);
  return state.settings;
}

async function renderThumbs(el, previews, onPick) {
  el.innerHTML = "";
  for (const p of previews || []) {
    const btn = document.createElement("button");
    btn.className = "thumb";
    const img = document.createElement("img");
    img.src = await fileUrl(p.path);
    const label = document.createElement("span");
    label.textContent = p.label;
    btn.append(img, label);
    btn.addEventListener("click", () => onPick(p));
    el.appendChild(btn);
  }
}

function renderPresets() {
  $("preset-list").innerHTML = state.presets.map((p) =>
    `<div class="card"><h3>${p.label}</h3>
     <p>Preview it on your clip in Anime Relight, click to apply.</p>
     <button data-preset="${p.id}">Use in Relight</button></div>`).join("");
  document.querySelectorAll("[data-preset]").forEach((b) =>
    b.addEventListener("click", () => {
      goto("relight"); renderRelight(b.dataset.preset);
    }));
  $("custom-preset-list").innerHTML = state.custom_presets.length
    ? state.custom_presets.map((name) =>
      `<div class="card"><h3>${name}</h3><p>Your custom preset.</p>
       <button data-del-preset="${name}">Delete</button></div>`).join("")
    : `<div class="card"><p>No custom presets yet — dial in a look in
       Anime Relight and save it.</p></div>`;
  document.querySelectorAll("[data-del-preset]").forEach((b) =>
    b.addEventListener("click", async () => {
      const r = await api("POST", "/api/custom-preset",
        { name: b.dataset.delPreset, delete: true });
      state.custom_presets = r.custom_presets; renderPresets();
    }));
}

function renderExtensions() {
  $("extension-list").innerHTML = state.extensions.map((e) =>
    `<div class="card"><div class="ext-head"><h3>${e.name}</h3>
      <span class="pill ${e.enabled ? "on" : ""}">${e.enabled ? "enabled" : "off"}</span></div>
     <p><b>${e.host}</b> · v${e.version}${e.builtin ? "" : " · custom"}</p>
     <p>${e.description}</p><p class="hint">${e.install_hint || ""}</p>
     <button data-ext="${e.id}" data-on="${e.enabled ? 0 : 1}">
       ${e.enabled ? "Disable" : "Enable"}</button></div>`).join("");
  document.querySelectorAll("[data-ext]").forEach((b) =>
    b.addEventListener("click", async () => {
      const r = await api("POST", "/api/extension/toggle",
        { id: b.dataset.ext, enabled: b.dataset.on === "1" });
      state.extensions = r.extensions; renderExtensions();
    }));
}

async function refreshStatus() {
  state = await api("GET", "/api/status");
  $("version").textContent = "v" + state.version + " · desktop";
  $("home-status").textContent =
    `Engine ready · ${state.extensions.filter((e) => e.enabled).length} ` +
    `extensions enabled · ${state.custom_presets.length} custom presets`;
  applySettings(state.settings);
  renderPresets(); renderExtensions(); renderModels();
}

// ---- generate ----
$("gen-pick").addEventListener("click", async () => {
  if (!window.amvfx) return;
  const picked = await window.amvfx.pickFile();
  if (picked) {
    $("gen-input").value = picked;
    previewChosenClip(picked);
  }
});
$("gen-run").addEventListener("click", async () => {
  $("gen-status").textContent = "Generating passes locally…";
  try {
    const r = await runJob("generate", {
      input: $("gen-input").value, profile: $("gen-profile").value,
      image_format: $("gen-imgfmt").value,
      video_container: $("gen-container").value,
      video_codec: $("gen-codec").value,
      video_crf: Number($("gen-crf").value),
      export_fps: Number($("gen-fps").value) },
      "gen-progress");
    if (r.error) throw new Error(r.error);
    $("rel-job").value = r.job_dir;
    $("gen-status").textContent =
      `Done: ${r.job_dir} — presets below are rendered on YOUR clip.`;
    renderThumbs($("gen-previews"), r.preset_previews, (p) => {
      goto("relight"); renderRelight(p.preset);
    });
    loadRelightSequence();
  } catch (e) { $("gen-status").textContent = "Error: " + e.message; }
});

// ---- relight ----
$("rel-pick").addEventListener("click", async () => {
  if (window.amvfx) $("rel-job").value = await window.amvfx.pickFolder();
});
async function loadPresetPreviews() {
  $("rel-status").textContent = "Rendering presets on your clip…";
  const r = await runJob("preset-previews",
    { job_dir: $("rel-job").value }, "rel-progress")
    .catch((e) => ({ error: e.message }));
  if (r.error) { $("rel-status").textContent = "Error: " + r.error; return; }
  $("rel-status").textContent = "Click a preset — that's your clip.";
  renderThumbs($("rel-previews"), r.preset_previews,
    (p) => renderRelight(p.preset));
}
$("rel-previews-btn").addEventListener("click", loadPresetPreviews);

function sliderSettings() {
  const az = Number($("rel-az").value), el = Number($("rel-el").value);
  return {
    style: $("rel-style").value,
    cel_steps: Number($("rel-cel").value),
    specular_strength: Number($("rel-spec").value),
    shadow_strength: Number($("rel-shadow").value),
    glow_strength: Number($("rel-glow").value),
    key: { name: "key", azimuth: az, elevation: el,
           intensity: Number($("rel-int").value),
           color: $("rel-color").value },
  };
}
async function renderRelight(preset) {
  $("rel-status").textContent = "Relighting with all passes…";
  const body = { job_dir: $("rel-job").value };
  if (preset) body.preset = preset; else body.settings = sliderSettings();
  const name = $("rel-custom-name").value.trim();
  if (!preset && name) body.save_custom_preset = name;
  const r = await runJob("relight", body, "rel-progress")
    .catch((e) => ({ error: e.message }));
  if (r.error) { $("rel-status").textContent = "Error: " + r.error; return; }
  $("rel-status").textContent =
    `Relit ${r.frames} frame(s) using passes: ${(r.used_passes || []).join(", ")}` +
    ((r.derived || []).length ? ` · derived: ${r.derived.join(", ")}` : "");
  if (r.first_frame) {
    const img = $("rel-result");
    img.src = await fileUrl(r.first_frame); img.hidden = false;
  }
  if (body.save_custom_preset) refreshStatus();
}
$("rel-render").addEventListener("click", () => renderRelight(null));
$("rel-save-custom").addEventListener("click", () => {
  if (!$("rel-custom-name").value.trim()) {
    $("rel-status").textContent = "Name your custom preset first.";
    return;
  }
  renderRelight(null);
});

// ---- updates ----
async function checkUpdates() {
  $("update-status").textContent = "Checking GitHub…";
  const info = await api("GET", "/api/update/check");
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
  $("update-notes").innerHTML = notes.map((n) => `<li>${n}</li>`).join("");
  return info;
}
$("update-check").addEventListener("click", checkUpdates);
$("update-apply").addEventListener("click", async () => {
  $("update-status").textContent = "Updating (preserving your data)…";
  const r = await runJob("update-apply", {}, "upd-progress")
    .catch((e) => ({ error: e.message }));
  if (r.updated) {
    let left = 5;
    const tick = () => {
      $("update-status").textContent =
        `Updated to v${r.version}. Restarting AMVFX in ${left}s… ` +
        "(settings, presets and models preserved)";
      if (left-- <= 0) {
        if (window.amvfx && window.amvfx.relaunch) window.amvfx.relaunch();
        else location.reload();
        return;
      }
      setTimeout(tick, 1000);
    };
    tick();
  } else {
    $("update-status").textContent = r.error || "Already up to date.";
  }
});
$("open-installer").addEventListener("click", () => {
  if (window.amvfx) window.amvfx.openInstaller();
});
["upd-auto", "upd-interval", "upd-countdown"].forEach((id) =>
  $(id).addEventListener("change", () => saveSettings({
    auto_update: $("upd-auto").checked,
    update_interval_hours: Number($("upd-interval").value),
    update_countdown_seconds: Number($("upd-countdown").value),
  })));

function startCountdown(seconds, latest) {
  clearInterval(countdownTimer);
  let left = seconds;
  const box = $("update-countdown");
  box.hidden = false; goto("updates");
  const tick = () => {
    $("countdown-text").textContent =
      `AMVFX ${latest} will auto-update in ${left}s — your settings, ` +
      `custom presets, models and venv are preserved.`;
    if (left-- <= 0) {
      clearInterval(countdownTimer); box.hidden = true;
      $("update-apply").click();
    }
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

// ---- customize ----
document.querySelectorAll("[data-theme]").forEach((b) =>
  b.addEventListener("click", () => {
    const pair = THEME_ACCENTS[b.dataset.theme] || [];
    saveSettings({ theme: b.dataset.theme,
                   accent: pair[0], accent2: pair[1] });
  }));
document.querySelectorAll("[data-accent]").forEach((b) =>
  b.addEventListener("click", () => saveSettings(
    { accent: b.dataset.accent, accent2: b.dataset.accent2 })));
reducedMotionQuery.addEventListener("change", () =>
  applySettings(state.settings));
document.querySelectorAll("[data-nav]").forEach((b) =>
  b.addEventListener("click", () => saveSettings({ nav_layout: b.dataset.nav })));
document.querySelectorAll("[data-density]").forEach((b) =>
  b.addEventListener("click", () => saveSettings({ density: b.dataset.density })));
$("set-hero-pick").addEventListener("click", async () => {
  if (window.amvfx) $("set-hero").value = await window.amvfx.pickFile();
});
$("set-save").addEventListener("click", async () => {
  await saveSettings({
    accent: $("set-accent").value, accent2: $("set-accent2").value,
    animations: $("set-animations").checked,
    motion: $("set-motion").value,
    hero_media: $("set-hero").value.trim(),
  });
  $("set-status").textContent = "Saved — kept across updates and reinstalls.";
});

// ---- hero particle loop (original canvas animation) ----
(function heroLoop() {
  const canvas = $("hero-canvas");
  const ctx = canvas.getContext("2d");
  let parts = [];
  function resize() {
    canvas.width = canvas.offsetWidth; canvas.height = canvas.offsetHeight;
    parts = Array.from({ length: 70 }, () => ({
      x: Math.random() * canvas.width, y: Math.random() * canvas.height,
      r: Math.random() * 2.4 + .6, s: Math.random() * .9 + .25,
      hue: Math.random() < .5 ? "255,46,99" : "8,217,214" }));
  }
  resize(); addEventListener("resize", resize);
  (function frame() {
    requestAnimationFrame(frame);
    if (document.hidden ||
        document.body.classList.contains("no-anim")) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    for (const p of parts) {
      p.y -= p.s; p.x += Math.sin(p.y / 40) * .4;
      if (p.y < -4) { p.y = canvas.height + 4; p.x = Math.random() * canvas.width; }
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 7);
      ctx.fillStyle = `rgba(${p.hue},.75)`; ctx.fill();
    }
  })();
})();

refreshStatus().then(checkUpdates).catch((e) => {
  $("home-status").textContent = "Engine not reachable: " + e.message;
});

// ---- full preview player (video file OR frame sequence) ----
function fmtTime(t) {
  if (!isFinite(t)) t = 0;
  const m = Math.floor(t / 60), s = (t % 60).toFixed(2).padStart(5, "0");
  return `${m}:${s}`;
}
class Player {
  constructor(prefix, onFrame) {
    this.pre = prefix; this.onFrame = onFrame || (() => {});
    this.mode = "none"; this.frames = []; this.fps = 24;
    this.frame = 0; this.playing = false; this.timer = null;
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
    $(p + "-mute").addEventListener("click", (e) => {
      this.video.muted = !this.video.muted;
      e.target.textContent = this.video.muted ? "🔇" : "🔊";
    });
    $(p + "-full").addEventListener("click", () => {
      const el = $(p + "-player");
      if (el.requestFullscreen) el.requestFullscreen();
    });
    this.seek.addEventListener("input", () => {
      const frac = Number(this.seek.value) / 1000;
      if (this.mode === "video" && this.video.duration) {
        this.video.currentTime = frac * this.video.duration;
      } else if (this.mode === "sequence" && this.frames.length) {
        this.showFrame(Math.floor(frac * (this.frames.length - 1)));
      }
    });
    this.video.addEventListener("timeupdate", () => this.syncVideo());
    this.video.addEventListener("loadedmetadata", () => this.syncVideo());
    this.video.addEventListener("ended", () => {
      if ($(p + "-loop").checked) { this.video.currentTime = 0; this.video.play(); }
      else this.setPlaying(false);
    });
    this.video.addEventListener("click", () => this.toggle());
  }
  setPlaying(on) {
    this.playing = on;
    $(this.pre + "-play").textContent = on ? "⏸" : "▶";
  }
  async loadVideo(path) {
    this.mode = "video"; this.frames = [];
    this.img.hidden = true; this.overlay.hidden = true;
    this.video.hidden = false;
    $(this.pre + "-empty").hidden = true;
    this.video.src = await fileUrl(path);
    this.video.playbackRate = this.speed;
    this.video.play().then(() => this.setPlaying(true))
      .catch(() => this.setPlaying(false));
  }
  async loadSequence(frames, fps) {
    this.mode = "sequence"; this.frames = frames || [];
    this.fps = fps || 24;
    this.video.hidden = true; this.video.pause();
    this.img.hidden = false;
    $(this.pre + "-empty").hidden = this.frames.length > 0;
    await this.showFrame(0);
  }
  async showFrame(i) {
    if (!this.frames.length) return;
    this.frame = Math.max(0, Math.min(i, this.frames.length - 1));
    this.img.src = await fileUrl(this.frames[this.frame]);
    this.seek.value = this.frames.length > 1
      ? Math.round(1000 * this.frame / (this.frames.length - 1)) : 0;
    $(this.pre + "-time").textContent =
      `${fmtTime(this.frame / this.fps)} / ` +
      `${fmtTime(this.frames.length / this.fps)} · frame ` +
      `${this.frame + 1}/${this.frames.length}`;
    this.onFrame(this.frame);
  }
  syncVideo() {
    if (this.mode !== "video") return;
    const v = this.video;
    if (v.duration) this.seek.value = Math.round(1000 * v.currentTime / v.duration);
    const frame = Math.floor(v.currentTime * this.fps);
    $(this.pre + "-time").textContent =
      `${fmtTime(v.currentTime)} / ${fmtTime(v.duration)} · frame ${frame}`;
    if (frame !== this.frame) { this.frame = frame; this.onFrame(frame); }
  }
  playSeq() {
    clearInterval(this.timer);
    this.timer = setInterval(() => {
      let next = this.frame + 1;
      if (next >= this.frames.length) {
        if ($(this.pre + "-loop").checked) next = 0;
        else { this.pause(); return; }
      }
      this.showFrame(next);
    }, 1000 / (this.fps * this.speed));
  }
  pause() {
    clearInterval(this.timer);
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
    if (this.mode !== "sequence") return;
    this.playSeq();
    this.setPlaying(true);
  }
  toggleMute() {
    this.video.muted = !this.video.muted;
    $(this.pre + "-mute").textContent = this.video.muted ? "🔇" : "🔊";
  }
  toggleLoop() {
    const box = $(this.pre + "-loop");
    box.checked = !box.checked;
  }
  fullscreen() {
    const el = $(this.pre + "-player");
    if (el.requestFullscreen) el.requestFullscreen();
  }
  step(delta) {
    this.pause();
    if (this.mode === "sequence") this.showFrame(this.frame + delta);
    else if (this.mode === "video") {
      const dur = isFinite(this.video.duration)
        ? this.video.duration : Infinity;
      this.video.currentTime = Math.min(dur, Math.max(0,
        this.video.currentTime + delta / this.fps));
    }
  }
}

const genPlayer = new Player("gen");
let relightBusy = false, relightQueued = false;
async function liveRelight() {
  if (!$("rel-live").checked || !$("rel-job").value) return;
  if (relightBusy) { relightQueued = true; return; }
  relightBusy = true;
  try {
    const r = await api("POST", "/api/relight-frame", {
      job_dir: $("rel-job").value, frame: relPlayer.frame,
      settings: sliderSettings() });
    if (r.path) {
      relPlayer.overlay.src =
        (await fileUrl(r.path)) + "&t=" + Date.now();
      relPlayer.overlay.hidden = false;
    }
  } catch (e) { /* keep playing */ }
  relightBusy = false;
  if (relightQueued) { relightQueued = false; liveRelight(); }
}
const relPlayer = new Player("rel", () => liveRelight());
let liveTimer = null;
["rel-az", "rel-el", "rel-int", "rel-color", "rel-cel", "rel-spec",
 "rel-shadow", "rel-glow", "rel-style"].forEach((id) =>
  $(id).addEventListener("input", () => {
    clearTimeout(liveTimer); liveTimer = setTimeout(liveRelight, 120);
  }));

async function loadRelightSequence() {
  const job = $("rel-job").value;
  if (!job) return;
  const r = await api("GET",
    "/api/job-frames?job_dir=" + encodeURIComponent(job));
  if (r.frames && r.frames.length) {
    await relPlayer.loadSequence(r.frames, r.fps);
    liveRelight();
  }
}
$("rel-job").addEventListener("change", loadRelightSequence);

// generate: preview chosen clip immediately (browse, type, or drop)
function previewChosenClip(path) {
  path = (path || "").trim();
  if (!path) return;
  if (/\.(mp4|mov|mkv|webm|m4v|avi)$/i.test(path)) {
    genPlayer.loadVideo(path);
    $("gen-status").textContent = "Previewing " + path.split(/[\\/]/).pop();
  } else if (/\.(png|jpe?g|gif|webp|tiff?)$/i.test(path)) {
    genPlayer.loadSequence([path], 24);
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
const genStage = $("gen-player");
genStage.addEventListener("dragover", (e) => e.preventDefault());
genStage.addEventListener("drop", (e) => {
  e.preventDefault();
  const file = e.dataTransfer.files && e.dataTransfer.files[0];
  const path = file && (file.path || file.name);
  if (path) { $("gen-input").value = path; previewChosenClip(path); }
});
genPlayer.video.addEventListener("error", () => {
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
      e.altKey) return;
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
function renderModels() {
  const all = state.models || [];
  const q = (($("models-filter") || {}).value || "").toLowerCase();
  const models = q ? all.filter((m) =>
    (m.name + " " + m.pass + " " + m.repo + " " + m.license)
      .toLowerCase().includes(q)) : all;
  const missingDeps = state.gpu_deps_missing || [];
  $("models-status").textContent =
    `${all.filter((m) => m.installed).length}/${all.length} models installed` +
    (q ? ` · showing ${models.length} matching "${q}"` : "") +
    (missingDeps.length
      ? ` · GPU deps missing (${missingDeps.join(", ")}) — GPU generate installs them automatically`
      : " · GPU deps ready");
  $("model-list").innerHTML = models.map((m) =>
    `<div class="card"><div class="ext-head"><h3>${m.name}</h3>
      <span class="pill ${m.installed ? "on" : ""}">${m.installed ? "installed" : "not installed"}</span></div>
     <p><b>${m.pass}</b> · ${m.profile} · ${m.media} · ${m.license}</p>
     <p>${m.notes}</p><p class="hint">${m.repo}${m.wired ? "" : " · discoverable (not wired yet)"}</p>
     <button data-model="${m.id}">${m.installed ? "Reinstall / verify" : "Install"}</button></div>`).join("");
  document.querySelectorAll("[data-model]").forEach((b) =>
    b.addEventListener("click", async () => {
      await runJob("install-model", { model: b.dataset.model },
                   "models-progress").catch((e) => alert(e.message));
      refreshStatus();
    }));
}
$("models-refresh").addEventListener("click", refreshStatus);
$("models-filter").addEventListener("input", renderModels);
$("models-install-lite").addEventListener("click", async () => {
  await runJob("install-profile", { profile: "lite" }, "models-progress")
    .catch((e) => alert(e.message));
  refreshStatus();
});
$("models-install-gpu").addEventListener("click", async () => {
  await runJob("install-profile", { profile: "gpu" }, "models-progress")
    .catch((e) => alert(e.message));
  refreshStatus();
});
$("discover-run").addEventListener("click", async () => {
  const q = $("discover-q").value.trim() || $("discover-pass").value;
  $("discover-list").innerHTML = "<div class='card'><p>Searching Hugging Face…</p></div>";
  const r = await api("GET", "/api/models/discover?q=" +
    encodeURIComponent(q));
  if (r.error) {
    $("discover-list").innerHTML =
      `<div class="card"><p>Discovery failed: ${r.error}</p></div>`;
    return;
  }
  $("discover-list").innerHTML = (r.results || []).map((m) =>
    `<div class="card"><div class="ext-head"><h3>${m.repo}</h3>
      <span class="pill ${m.installed ? "on" : ""}">${m.installed ? "installed" : (m.in_library ? "in library" : "discovered")}</span></div>
     <p>${(m.downloads || 0).toLocaleString()} downloads · ♥ ${m.likes || 0}` +
     `${m.license ? " · " + m.license : ""}${m.gated ? " · gated" : ""}</p>
     <button data-discover="${m.repo}">Install</button></div>`).join("");
  document.querySelectorAll("[data-discover]").forEach((b) =>
    b.addEventListener("click", async () => {
      await runJob("install-model", { model: b.dataset.discover },
                   "models-progress").catch((e) => alert(e.message));
      refreshStatus();
    }));
});


// ---- changelog: latest update + full archive ----
function changelogHtml(entry) {
  if (!entry) return "<p class='hint'>No changelog yet.</p>";
  return `<h3>${entry.version} <span class="pill">${entry.date}</span></h3>` +
    "<ul>" + entry.items.map((i) => `<li>${i}</li>`).join("") + "</ul>";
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
