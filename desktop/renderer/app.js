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

function applySettings(s) {
  document.body.dataset.theme = s.theme || "midnight";
  document.body.dataset.density = s.density || "comfortable";
  document.body.classList.toggle("no-anim", !s.animations);
  document.documentElement.style.setProperty("--accent", s.accent || "#ff2e63");
  document.documentElement.style.setProperty("--accent2", s.accent2 || "#08d9d6");
  $("app").className = "nav-" + (s.nav_layout || "vertical");
  $("set-accent").value = s.accent || "#ff2e63";
  $("set-accent2").value = s.accent2 || "#08d9d6";
  $("set-animations").checked = !!s.animations;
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
  renderPresets(); renderExtensions();
}

// ---- generate ----
$("gen-pick").addEventListener("click", async () => {
  if (window.amvfx) $("gen-input").value = await window.amvfx.pickFile();
});
$("gen-run").addEventListener("click", async () => {
  $("gen-status").textContent = "Generating passes locally…";
  try {
    const r = await runJob("generate", {
      input: $("gen-input").value, profile: $("gen-profile").value },
      "gen-progress");
    if (r.error) throw new Error(r.error);
    $("rel-job").value = r.job_dir;
    $("gen-status").textContent =
      `Done: ${r.job_dir} — presets below are rendered on YOUR clip.`;
    renderThumbs($("gen-previews"), r.preset_previews, (p) => {
      goto("relight"); renderRelight(p.preset);
    });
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
  $("update-status").textContent = r.updated
    ? `Updated to v${r.version}. Restart AMVFX to use it.`
    : (r.error || "Already up to date.");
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
  b.addEventListener("click", () => saveSettings({ theme: b.dataset.theme })));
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
    if (document.body.classList.contains("no-anim")) return;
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
