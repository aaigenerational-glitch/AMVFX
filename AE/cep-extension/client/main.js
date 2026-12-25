/* AMVFX CEP panel (Window > Extensions > AMVFX) — the .zxp panel.
 *
 * Architecture fix (John's errors, 2026-12-10): the old panel built
 * ExtendScript calls by string-concatenating Windows paths into a JS
 * string literal (backslashes corrupted), defaulted to "~/AMVFX" +
 * "python3" (both wrong on Windows), and discarded engine output, so
 * generate/import/relight failed silently. Now:
 *  - engine work runs via Node (child_process) with streamed progress
 *    and the real stderr surfaced in the panel;
 *  - ExtendScript is only used for AE itself (pickers, selected clip,
 *    import/build comp) and always receives JSON.stringify'd args;
 *  - install folder + python auto-detect (venv first).
 */
(function () {
"use strict";
var cs = new CSInterface();
var node = null;
try { node = { fs: require("fs"), path: require("path"), os: require("os"),
               cp: require("child_process") }; } catch (e) { node = null; }
var $ = function (id) { return document.getElementById(id); };
var PASSES = ["source","alpha","depth","normal","basecolor","roughness",
              "metallic","specular","ao"];
var GPU_ONLY_PASSES = ["basecolor","roughness","metallic","specular"];
/* Profile/pass coherence: all passes default on, so the profile
 * must default to gpu and auto-switch back if GPU-only passes are
 * chosen on lite (John's exit-2 error, 2026-12-15). */
function cohereProfile() {
  var blocked = GPU_ONLY_PASSES.filter(function (p) { return chosen[p]; });
  if (blocked.length && $("profile").value === "lite") {
    $("profile").value = "gpu";
    status("Profile switched lite -> gpu: " + blocked.join(", ") +
           " need Marigold intrinsics.", "ok");
    return true;
  }
  return false;
}
var PRESETS = ["studio_anime","sunset","neon_night","moonlight",
               "horror_red","anime_window","golden_hour"];
var isWin = navigator.platform.indexOf("Win") !== -1;
var state = { jobDir: "", frame: 0, frameCount: 0, selStart: -1, selEnd: -1,
              lights: defaultLights(), ambientColor: "#8899bb",
              busy: false, importBusy: false,
              queue: [], queueRunning: false, queueSeq: 0,
              engineChild: null, engineCancelled: false };
/* Comp-layer sync (Stage from AE timeline / Use selected comp
 * layer): last host snapshot + the user's per-role picks, kept as
 * {index, name} so a poll can re-find the same layer after the
 * comp changes. pendingRelightLayer is the comp layer a relight
 * render must import back above (see relRender). */
var activeTab = "generate";
var compState = { compName: "", layers: [], selectedLayers: [],
                  error: "" };
var compSel = { character: null, plate: null, light: null,
                relight: null };
var compPollBusy = false, compLayersSig = "";
var pendingRelightLayer = null;

function defaultLights() {
  return [
    {name:"key", enabled:true, azimuth:315, elevation:45, intensity:1.6,
     color:"#ffd9a8", kind:"point", x:0, y:0, distance:2.2, radius:2.5,
     wrap:0.35, cone_angle:45, cone_softness:0.4},
    {name:"fill", enabled:true, azimuth:45, elevation:20, intensity:0.55,
     color:"#a8c8ff", kind:"point", x:0, y:0, distance:2.4, radius:3.0,
     wrap:0.6, cone_angle:45, cone_softness:0.4},
    {name:"rim", enabled:true, azimuth:180, elevation:35, intensity:1.1,
     color:"#ffffff", kind:"rim", x:0, y:0, distance:2.0, radius:2.2,
     wrap:0.15, cone_angle:45, cone_softness:0.4},
    {name:"back", enabled:false, azimuth:180, elevation:10, intensity:0.8,
     color:"#ff88cc", kind:"point", x:0, y:0, distance:2.6, radius:3.0,
     wrap:0.5, cone_angle:45, cone_softness:0.4}
  ];
}
var LOOK = [
  ["exposure","Exposure",0.2,2.5,0.01,1], ["cel_steps","Cel steps",0,6,1,3],
  ["contrast","Contrast",0.5,1.8,0.01,1],
  ["glow_strength","Rays / glow",0,1.5,0.01,0.25],
  ["specular_strength","Specular",0,2,0.01,1],
  ["shadow_strength","Cast shadows",0,1,0.01,0.45],
  ["rim_strength","Rim glow",0,1,0.01,0.35],
  ["ambient_intensity","Ambient",0,1,0.01,0.22],
  ["gobo_strength","Gobo strength",0,1,0.01,0],
  ["gobo_angle","Gobo angle",-90,90,1,0],
  ["gobo_scale","Gobo scale",0.25,4,0.05,1],
  ["gobo_softness","Gobo softness",0,1,0.01,0.35],
  ["god_rays_strength","God rays",0,2,0.01,0],
  ["god_rays_falloff","God rays falloff",0.1,4,0.05,1],
  ["shadow_tint_strength","Shadow tint",0,1,0.01,0]
];
var look = {}; LOOK.forEach(function (l) { look[l[0]] = l[5]; });

/* ---------- remembered settings (generate + relight) ----------
 * Only the install folder, job folder and Customize used to
 * persist: profile/speed/passes/auto-import/python/source and the
 * whole relight rig (preset/style/lights/look) reset on every
 * panel restart. They now persist under one versioned key.
 * Stored values are untrusted (hand-edited, or written by a
 * newer/older panel), so restore goes through the same sanitizer
 * as save: unknown enum values fall back to the defaults, numbers
 * clamp to the slider ranges, lights are rebuilt field by field
 * (bounded count, unique safe names, hex colours), paths lose
 * control characters and are length-capped. Nothing stored can
 * put a control into a state the UI itself cannot produce. */
var chosen = {};
PASSES.forEach(function (p) { chosen[p] = true; });
var REMEMBERED_KEY = "amvfxRememberedSettings";
function clampNum(v, min, max, fallback) {
  var n = (typeof v === "number") ? v : parseFloat(v);
  if (!isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, n));
}
function cleanPath(v) {
  return (typeof v === "string")
    ? v.replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 2048) : "";
}
function sanitizeLights(raw) {
  if (!Array.isArray(raw)) return defaultLights();
  var out = [], seen = {};
  raw.slice(0, 12).forEach(function (l, i) {
    if (!l || typeof l !== "object") return;
    var name = String(l.name || "")
      .replace(/[^A-Za-z0-9 _-]/g, "").trim().slice(0, 32) ||
      ("light" + (i + 1));
    var base = name, k = 2;
    while (seen[name]) { name = (base + "-" + k).slice(0, 32); k++; }
    seen[name] = true;
    var az = clampNum(l.azimuth, -3600, 3600, 0);
    out.push({
      name: name,
      enabled: l.enabled !== false,
      azimuth: Math.round(((az % 360) + 360) % 360),
      elevation: Math.round(clampNum(l.elevation, -90, 90, 30)),
      intensity: clampNum(l.intensity, 0, 3, 0.9),
      color: /^#[0-9a-f]{6}$/i.test(l.color || "")
        ? String(l.color).toLowerCase() : "#ffffff",
      kind: ["point", "spot", "rim"].indexOf(l.kind) >= 0
        ? l.kind : "point",
      x: clampNum(l.x, -1, 1, 0), y: clampNum(l.y, -1, 1, 0),
      distance: clampNum(l.distance, 0.05, 100, 2.2),
      radius: clampNum(l.radius, 0.05, 100, 2.5),
      wrap: clampNum(l.wrap, 0, 1, 0.35),
      cone_angle: clampNum(l.cone_angle, 1, 180, 45),
      cone_softness: clampNum(l.cone_softness, 0, 1, 0.4)
    });
  });
  return out.length ? out : defaultLights();
}
function sanitizeRemembered(raw) {
  var r = (raw && typeof raw === "object") ? raw : {};
  if (r.settings && typeof r.settings === "object") r = r.settings;
  var passes = Array.isArray(r.passes)
    ? PASSES.filter(function (p) { return r.passes.indexOf(p) >= 0; })
    : PASSES.slice();
  var lookOut = {};
  LOOK.forEach(function (spec) {
    var v = clampNum(r.look && r.look[spec[0]], spec[2], spec[3],
                     spec[5]);
    lookOut[spec[0]] = (spec[4] === 1) ? Math.round(v) : v;
  });
  return {
    profile: ["gpu", "lite"].indexOf(r.profile) >= 0 ? r.profile : "gpu",
    speedProfile: ["ultra", "speed", "balanced", "quality"]
      .indexOf(r.speedProfile) >= 0 ? r.speedProfile : "balanced",
    passes: passes,
    autoImport: r.autoImport !== false,
    python: cleanPath(r.python),
    source: cleanPath(r.source),
    relPreset: PRESETS.indexOf(r.relPreset) >= 0 ? r.relPreset : "",
    relStyle: ["anime", "realistic"].indexOf(r.relStyle) >= 0
      ? r.relStyle : "anime",
    lights: sanitizeLights(r.lights),
    ambientColor: /^#[0-9a-f]{6}$/i.test(r.ambientColor || "")
      ? String(r.ambientColor).toLowerCase() : "#8899bb",
    look: lookOut
  };
}
function loadRemembered() {
  try {
    return sanitizeRemembered(
      JSON.parse(localStorage.getItem(REMEMBERED_KEY) || "null"));
  } catch (e) { return sanitizeRemembered(null); }
}
function collectRemembered() {
  return sanitizeRemembered({
    profile: $("profile").value,
    speedProfile: $("speedProfile").value,
    passes: PASSES.filter(function (p) { return chosen[p]; }),
    autoImport: $("autoImport").checked,
    python: $("py").value, source: $("src").value,
    relPreset: $("relPreset").value, relStyle: $("relStyle").value,
    lights: state.lights,
    ambientColor: ($("ambientColor") || {}).value ||
      state.ambientColor || "#8899bb",
    look: look
  });
}
var remembered = loadRemembered();
function saveRemembered() {
  try {
    remembered = collectRemembered();
    localStorage.setItem(REMEMBERED_KEY,
      JSON.stringify({ version: 1, settings: remembered }));
  } catch (e) {}
}
/* Lights/look/passes are applied before their controls are built
 * below (chips, look sliders, light cards read them), so the
 * first paint already shows the remembered rig. */
state.lights = remembered.lights;
state.ambientColor = remembered.ambientColor;
LOOK.forEach(function (spec) { look[spec[0]] = remembered.look[spec[0]]; });
PASSES.forEach(function (p) {
  chosen[p] = remembered.passes.indexOf(p) >= 0; });
function applyRemembered(r) {
  $("profile").value = r.profile;
  $("speedProfile").value = r.speedProfile;
  $("autoImport").checked = r.autoImport;
  $("py").value = r.python;
  $("src").value = r.source;
  $("relPreset").value = r.relPreset;
  $("relStyle").value = r.relStyle;
  if ($("ambientColor")) $("ambientColor").value = r.ambientColor;
  // Preview only a source that still exists: a moved/deleted clip
  // keeps its remembered path visible for re-picking, without a
  // broken-media box pretending it loaded.
  if (r.source && exists(expandHome(r.source)))
    previewSource(expandHome(r.source));
}

/* ---------- status / progress / log ---------- */
function status(msg, kind) {
  var el = $("status"); el.textContent = msg;
  el.className = "status" + (kind ? " " + kind : "");
}
function progress(pct) {
  $("progressWrap").classList.toggle("hidden", pct === null);
  if (pct !== null) $("progressBar").style.width =
    Math.max(0, Math.min(100, pct)) + "%";
}
function logLine(t) {
  var el = $("log"); el.classList.remove("hidden");
  el.textContent = (el.textContent + t).slice(-6000);
  el.scrollTop = el.scrollHeight;
}

/* ---------- host bridge (JSON args only) ---------- */
function host(fn, argObj, cb) {
  var script = fn + "(" + JSON.stringify(JSON.stringify(argObj || {})) + ")";
  cs.evalScript(script, function (res) {
    if (!res || res === "EvalScript error.") {
      cb("ERROR:ExtendScript host did not respond (" + fn + "). " +
         "Restart After Effects; if it persists, reinstall the extension.");
      return;
    }
    cb(res);
  });
}
function hostResult(res) {  // "OK:..." / "ERROR:..."
  if (res.indexOf("OK:") === 0) return res.slice(3);
  status(res.replace(/^ERROR:/, ""), "err"); return null;
}

/* ---------- engine discovery ---------- */
function expandHome(p) {
  if (!p) return p;
  if (p === "~" || p.indexOf("~/") === 0 || p.indexOf("~\\") === 0) {
    var home = node ? node.os.homedir() : "";
    return home + p.slice(1);
  }
  return p;
}
function exists(p) { try { return !!(node && p && node.fs.existsSync(p)); }
                      catch (e) { return false; } }
function detectInstallDir() {
  var saved = localStorage.getItem("amvfxDir");
  var cands = [saved];
  if (node) {
    var home = node.os.homedir();
    cands = cands.concat([home + "/AMVFX", home + "/amvfx",
      isWin ? "C:\\AMVFX" : "/opt/AMVFX", home + "/Documents/AMVFX"]);
    // The installer's Windows default is %LOCALAPPDATA%\AMVFX;
    // without it the panel reported "engine not found" on a
    // standard install and made the user Browse to it by hand.
    if (isWin && typeof process !== "undefined" &&
        process.env && process.env.LOCALAPPDATA)
      cands.splice(1, 0, process.env.LOCALAPPDATA + "\\AMVFX");
  }
  for (var i = 0; i < cands.length; i++) {
    var c = expandHome(cands[i] || "");
    if (c && exists(c + "/amvfx/__init__.py")) return c;
  }
  return expandHome(saved || (node ? node.os.homedir() + "/AMVFX" : ""));
}
function pythonCmd() {
  var manual = $("py").value.trim();
  if (manual) return manual;
  var dir = expandHome($("amvfxDir").value.trim());
  var venv = dir + (isWin ? "\\.venv\\Scripts\\python.exe"
                          : "/.venv/bin/python");
  if (exists(venv)) return venv;
  return isWin ? "py" : "python3";
}
function engineCheck() {
  var dir = expandHome($("amvfxDir").value.trim());
  var pill = $("enginePill");
  if (!node) { pill.textContent = "no Node in panel"; pill.className = "pill err";
    status("This CEP build has Node disabled, so the engine cannot run " +
           "from the panel. Reinstall the AMVFX extension (manifest " +
           "enables Node).", "err"); return; }
  if (!exists(dir + "/amvfx/__init__.py")) {
    pill.textContent = "engine not found"; pill.className = "pill err";
    status("AMVFX engine not found in “" + dir + "”. Browse to your AMVFX " +
           "install folder (the one containing the amvfx folder).", "err");
    return;
  }
  pill.textContent = "engine ready"; pill.className = "pill ok";
  localStorage.setItem("amvfxDir", dir);
}

/* Run the local engine, streaming output; cb(err, tail).
 * opts.maxTail: bytes of output kept for cb (default 4000 -- too
 * small for a JSON report). opts.acceptCodes: exit codes that are
 * a result, not a failure (system-check exits 1 when warnings
 * exist; its JSON report is still the answer). opts.quiet: keep
 * machine-readable output out of the human log. */
function runEngine(args, label, cb, opts) {
  opts = opts || {};
  /* Every exit path calls cb exactly once with an error: the
   * early returns used to drop it, so callers waiting on the
   * callback (generate auto-import, preset previews, plugin
   * detection, staging) hung silently with no failure named. */
  if (typeof cb !== "function") cb = function () {};
  function fail(msg) { status(msg, "err"); cb(new Error(msg), ""); }
  if (state.busy) {
    fail("Another AMVFX job is already running — wait for it to " +
         "finish, then retry " + label + "."); return; }
  if (!node) {
    fail("Node unavailable in panel — cannot run engine. " +
         "Reinstall the AMVFX extension (manifest enables Node).");
    return; }
  var dir = expandHome($("amvfxDir").value.trim());
  if (!exists(dir + "/amvfx/__init__.py")) {
    engineCheck();
    cb(new Error("AMVFX engine not found in " + dir), ""); return; }
  state.busy = true; progress(2); $("log").textContent = "";
  status(label + "…");
  var child;
  try {
    /* Thread caps + unbuffered: uncapped OMP/MKL threads each
     * reserve workspaces beside AE's RAM cache; Quality OOM'd
     * allocating 1 MB with the heap already full (v0.314.0). */
    var env = Object.assign({}, process.env, {
      PYTHONUNBUFFERED: "1", OMP_NUM_THREADS: "4",
      MKL_NUM_THREADS: "4", OPENBLAS_NUM_THREADS: "4",
      NUMEXPR_NUM_THREADS: "4" });
    child = node.cp.spawn(pythonCmd(), args,
      { cwd: dir, windowsHide: true, env: env });
  } catch (e) {
    state.busy = false; progress(null);
    fail("Could not start Python (“" + pythonCmd() + "”): " + e.message +
         ". Set the Python field to your AMVFX venv python.");
    return;
  }
  state.engineChild = child;
  state.engineCancelled = false;
  var tail = "";
  var maxTail = opts.maxTail || 4000;
  function onData(d) {
    var t = String(d); tail = (tail + t).slice(-maxTail);
    if (!opts.quiet) logLine(t);
    var m = t.match(/(\d{1,3})\s*%/g);
    if (m) progress(parseInt(m[m.length - 1], 10));
    var f = t.match(/frame\s+(\d+)\s*\/\s*(\d+)/i);
    if (f) progress(100 * (+f[1]) / Math.max(1, +f[2]));
  }
  child.stdout.on("data", onData);
  child.stderr.on("data", onData);
  var finished = false;  // Node fires 'error' AND 'close' on spawn
  function finish(err, code) {  // failure: settle exactly once
    if (finished) return; finished = true;
    state.busy = false;
    if (state.engineChild === child) state.engineChild = null;
    if (state.engineCancelled) {
      state.engineCancelled = false; progress(null);
      cb(new Error("cancelled"), tail); return; }
    if (err) { progress(null); cb(err, tail); return; }
    if (code === 0 || (opts.acceptCodes &&
        opts.acceptCodes.indexOf(code) >= 0)) { progress(100);
      setTimeout(function(){progress(null);}, 600); cb(null, tail); }
    else { progress(null);
      /* Plain cause+fix from the engine's error line, kept in
       * status AND the callback (queue detail used to keep only
       * "exit N", losing the cause). */
      var errLine = tail.split("\n").filter(function (l) {
        return l.indexOf("error:") >= 0; }).pop() ||
        tail.split("\n").slice(-6).join("\n");
      status(label + " failed (exit " + code + "): " + errLine,
             "err");
      cb(new Error(errLine), tail); }
  }
  child.on("error", function (e) {
    status(label + " failed to start: " + e.message, "err"); finish(e);
  });
  child.on("close", function (code) { finish(null, code); });
}

/* Cancel the running engine child (batch queue "Cancel current").
 * The runEngine callback still fires exactly once, with a
 * "cancelled" error, so the queue can mark the job and move on. */
function cancelEngine() {
  if (!state.engineChild) return false;
  state.engineCancelled = true;
  try { state.engineChild.kill(); } catch (e) {}
  return true;
}

/* ---------- tabs ---------- */
Array.prototype.forEach.call(document.querySelectorAll("#tabs button"),
  function (b) {
    b.addEventListener("click", function () { showTab(b.dataset.tab); });
  });
function showTab(name) {
  activeTab = name;
  Array.prototype.forEach.call(document.querySelectorAll("#tabs button"),
    function (b) { var on = b.dataset.tab === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false"); });
  Array.prototype.forEach.call(document.querySelectorAll(".tab"),
    function (s) { s.classList.toggle("active", s.id === "tab-" + name); });
  if (name === "library") { loadLibrary(); loadTimelineLibrary(); }
  if (name === "studio") refreshStage();
  // Comp-layer sync: read the timeline as soon as a tab that
  // shows it opens; the 3s poll keeps it current while visible.
  if (name === "studio" || name === "stage")
    refreshCompLayers(true);
  if (name === "color") {
    ccRefreshPresets();
    if (!$("ccJobDir").value.trim() && $("jobDir").value.trim())
      $("ccJobDir").value = $("jobDir").value.trim();
  }
}

/* ---------- pickers ---------- */
function pick(kind, inputId, after) {
  host(kind === "folder" ? "amvfxPickFolder" : "amvfxPickFile", {},
    function (res) {
      var p = hostResult(res); if (p === null) return;
      if (!p) return;  // cancelled
      $(inputId).value = p; if (after) after(p);
    });
}
$("pickDir").addEventListener("click", function () {
  pick("folder", "amvfxDir", engineCheck); });
$("pickSrc").addEventListener("click", function () {
  pick("file", "src", function (p) {
    state.selStart = state.selEnd = -1; previewSource(p);
    clearPendingRelightLayer(); saveRemembered(); }); });
$("pickJob").addEventListener("click", function () {
  pick("folder", "jobDir", function (p) { setJobDir(p); }); });
$("pickBg").addEventListener("click", function () {
  pick("file", "bgPath", function (p) { setBackground(p); }); });
$("clearBg").addEventListener("click", function () {
  $("bgPath").value = ""; setBackground(""); });
$("amvfxDir").addEventListener("change", engineCheck);
$("src").addEventListener("change", function () {
  state.selStart = state.selEnd = -1; previewSource($("src").value.trim());
  saveRemembered(); });
$("src").addEventListener("input", function () {
  // Typing a different path kept the timeline selection's frame
  // range, trimming the new clip to the old layer's in/out.
  state.selStart = state.selEnd = -1;
  clearPendingRelightLayer(); saveRemembered(); });
$("py").addEventListener("input", saveRemembered);
$("py").addEventListener("change", saveRemembered);
$("profile").addEventListener("change", function () {
  // Keep the stored pair coherent: lite + GPU-only passes would
  // be silently switched back to gpu on the next restart.
  cohereProfile(); saveRemembered(); });
$("speedProfile").addEventListener("change", saveRemembered);
$("autoImport").addEventListener("change", saveRemembered);
$("jobDir").addEventListener("change", function () {
  setJobDir($("jobDir").value.trim()); });

function fileUrl(p) {
  return "file:///" + String(p).replace(/\\/g, "/").replace(/^\//, "")
    .split("/").map(encodeURIComponent).join("/");
}
function previewSource(p) {
  var box = $("srcPreview"); box.innerHTML = "";
  if (!p) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  if (/\.(mp4|mov|webm|m4v|avi)$/i.test(p)) {
    box.innerHTML = '<video controls loop muted src="' + fileUrl(p) + '"></video>';
  } else if (/\.(png|jpe?g|gif|webp)$/i.test(p)) {
    box.innerHTML = '<img src="' + fileUrl(p) + '">';
  } else box.classList.add("hidden");
}

/* ---------- generate ---------- */
PASSES.forEach(function (p) {
  var chip = document.createElement("button");
  chip.className = "chip" + (chosen[p] ? " on" : "");
  chip.textContent = p; chip.type = "button";
  chip.addEventListener("click", function () {
    chosen[p] = !chosen[p]; chip.classList.toggle("on", chosen[p]);
    cohereProfile(); saveRemembered(); });
  $("passes").appendChild(chip);
});
$("sel").addEventListener("click", function () {
  status("Resolving the selected timeline clip…");
  host("amvfxSelectedSourceJson", {}, function (res) {
    var raw = hostResult(res); if (raw === null) return;
    try {
      var info = JSON.parse(raw);
      $("src").value = info.path;
      state.selStart = info.start; state.selEnd = info.end;
      previewSource(info.path); saveRemembered();
      clearPendingRelightLayer();
      status("Source set from timeline selection" +
        (info.start >= 0 ? " (frames " + info.start + "–" +
         (info.end - 1) + " of the source)." : ".") +
        (info.note ? " " + info.note : ""), "ok");
    } catch (e) { status("Selected-clip reply unreadable: " + raw, "err"); }
  });
});

/* Windows-safe default job-folder name, mirroring amvfx/naming.py:
 * raw "<stem>_amvfx" made uncreatable folders for long stems
 * (>255 component), illegal chars and whitespace/dot stems.
 * Sanitised/truncated names carry an FNV-1a hash of the original so
 * distinct clips never merge; safe names pass through unchanged. */
function amvfxHash8(text) {
  var utf8 = unescape(encodeURIComponent(text)), h = 0x811c9dc5, i;
  for (i = 0; i < utf8.length; i++) {
    h ^= utf8.charCodeAt(i);
    /* 32-bit multiply without Math.imul (ExtendScript is ES3) and
     * without float precision loss past 2^53. */
    var lo = (h & 0xffff) * 0x01000193;
    var hi = ((h >>> 16) * 0x01000193 & 0xffff) << 16;
    h = (lo + hi) >>> 0;
  }
  var hex = h.toString(16);
  while (hex.length < 8) hex = "0" + hex;
  return hex;
}
function amvfxUtf8Len(text) {
  return unescape(encodeURIComponent(text)).length;
}
function amvfxSafeJobName(stem) {
  var original = String(stem) + "_amvfx";
  try { original = original.normalize("NFC"); } catch (e) {}
  var core = original.slice(0, original.length - 6)
    .replace(/[<>:"\/\\|?*\u0000-\u001f\u007f]/g, "_")
    .replace(/^[ .]+/, "").replace(/[ .]+$/, "");
  if (!core) core = "clip";
  var candidate = core + "_amvfx";
  if (candidate === original && candidate.length <= 200 &&
      amvfxUtf8Len(candidate) <= 200) return candidate;
  var tag = "-" + amvfxHash8(original);
  while (core.length && (core.length + tag.length + 6 > 200 ||
         amvfxUtf8Len(core) + tag.length + 6 > 200))
    core = core.slice(0, core.length - 1).replace(/[ .]+$/, "");
  if (!core) core = "clip";
  return core + tag + "_amvfx";
}
function outFolderFor(src) {
  var norm = src.replace(/\\/g, "/");
  var dir = norm.slice(0, norm.lastIndexOf("/"));
  var base = norm.slice(norm.lastIndexOf("/") + 1).replace(/\.[^.]+$/, "");
  return dir + "/" + amvfxSafeJobName(base);
}
/* ---------- generate batch queue ----------
 * Generate used to be one clip, and clicking it (or anything else
 * engine-backed) while a job ran was a busy-reject. Now sources
 * queue: add the current source or pick several files, each job
 * snapshots profile/speed/passes/auto-import at add time, jobs run
 * one at a time with per-job queued/running/done/failed/cancelled
 * status, a failure (or cancel) never stops the rest, and a
 * summary lands when the queue drains. */
function queueCounts(jobs) {
  var c = { queued: 0, running: 0, done: 0, failed: 0,
            cancelled: 0, total: jobs.length };
  jobs.forEach(function (j) { if (c[j.status] !== undefined) c[j.status]++; });
  return c;
}
function queueSummaryText(jobs) {
  if (!jobs.length) return "Queue is empty.";
  var c = queueCounts(jobs);
  var parts = [];
  ["queued", "running", "done", "failed", "cancelled"]
    .forEach(function (k) { if (c[k]) parts.push(c[k] + " " + k); });
  return "Batch queue: " + parts.join(", ") + " of " + c.total + ".";
}
function queueHasActive(src) {
  return state.queue.some(function (j) {
    return j.src === src &&
      (j.status === "queued" || j.status === "running"); });
}
function renderQueue() {
  var box = $("queueList"); box.innerHTML = "";
  if (!state.queue.length)
    box.innerHTML = '<p class="hint emptyState">No clips queued ' +
      'yet — add the current source or files to run them in ' +
      'order.</p>';
  state.queue.forEach(function (job) {
    var row = document.createElement("div");
    row.className = "queueRow"; row.dataset.status = job.status;
    var name = document.createElement("span");
    name.className = "qName"; name.textContent = job.src;
    name.title = job.src + (job.detail ? " — " + job.detail : "");
    var st = document.createElement("span");
    st.className = "qStatus"; st.textContent = job.status;
    row.appendChild(name); row.appendChild(st);
    if (job.status === "queued") {
      var rm = document.createElement("button");
      rm.className = "ghost qRemove"; rm.type = "button";
      rm.textContent = "✕"; rm.title = "Remove from queue";
      rm.addEventListener("click", function () {
        state.queue = state.queue.filter(function (j) {
          return j.id !== job.id; });
        renderQueue();
      });
      row.appendChild(rm);
    }
    box.appendChild(row);
  });
  $("queueSummary").textContent = queueSummaryText(state.queue);
  $("queueCancel").disabled = !state.queueRunning;
}
function makeQueueJob(src, selStart, selEnd) {
  if (cohereProfile()) saveRemembered();
  var passes = PASSES.filter(function (p) { return chosen[p]; });
  if (!passes.length) return { error: "Choose at least one pass." };
  if (!exists(src))
    return { error: "Source file not found: " + src +
                    " — pick an existing clip." };
  return { id: ++state.queueSeq, src: src, out: outFolderFor(src),
           profile: $("profile").value,
           speedProfile: $("speedProfile").value, passes: passes,
           autoImport: $("autoImport").checked,
           selStart: selStart, selEnd: selEnd,
           status: "queued", detail: "", cancelRequested: false };
}
function enqueueSource(src, selStart, selEnd, quiet) {
  if (queueHasActive(src)) {
    if (!quiet) status("Already queued: " + src);
    return null;
  }
  var job = makeQueueJob(src, selStart, selEnd);
  if (job.error) { status(job.error, "err"); return null; }
  state.queue.push(job); renderQueue();
  if (!quiet)
    status("Queued " + src + " (" +
           queueCounts(state.queue).queued + " waiting).", "ok");
  return job;
}
var queuePumpTimer = null;
function pumpQueue() {
  if (state.queueRunning) return;
  var job = null;
  for (var i = 0; i < state.queue.length; i++)
    if (state.queue[i].status === "queued") { job = state.queue[i]; break; }
  if (!job) {
    var c = queueCounts(state.queue);
    if (c.total && (c.done || c.failed || c.cancelled)) {
      var summary = "Batch queue finished: " + c.done + " done, " +
        c.failed + " failed, " + c.cancelled + " cancelled of " +
        c.total + ".";
      status(summary, c.failed ? "err" : "ok");
      var lastDone = null;
      state.queue.forEach(function (j) {
        if (j.status === "done") lastDone = j; });
      if (lastDone) { setJobDir(lastDone.out); showTab("studio"); }
    }
    renderQueue(); return;
  }
  if (state.busy || state.importBusy) {
    /* Another engine job (or the previous job's auto-import) is
     * still running: wait for it instead of busy-rejecting. */
    clearTimeout(queuePumpTimer);
    queuePumpTimer = setTimeout(pumpQueue, 700);
    status("Batch queue waiting for the current job to finish…");
    return;
  }
  state.queueRunning = true;
  job.status = "running"; renderQueue();
  if (!exists(job.src)) {
    job.status = "failed";
    job.detail = "source file not found at run time";
    state.queueRunning = false; renderQueue(); pumpQueue(); return;
  }
  status("Will run: " + job.profile + " profile, " +
         job.speedProfile + " speed" +
         (job.speedProfile === "quality"
           ? " (alpha 1024, depth 518, Marigold 8 steps)"
           : job.speedProfile === "balanced"
             ? " (alpha 512, depth 384, Marigold 4 steps)" : "") +
         ", passes " + job.passes.join(","));
  var args = ["-m", "amvfx", job.src, "--out", job.out,
              "--profile", job.profile,
              "--speed-profile", job.speedProfile,
              "--passes", job.passes.join(",")];
  if (job.selStart >= 0 && job.selEnd > job.selStart)
    args = args.concat(["--start-frame", String(job.selStart),
                        "--end-frame", String(job.selEnd)]);
  runEngine(args, "Generating passes for " + job.src,
    function (err, tail) {
      state.queueRunning = false;
      if (err) {
        job.status = job.cancelRequested ? "cancelled" : "failed";
        job.detail = job.cancelRequested ? "cancelled by user"
          : String(err.message || err);
        status("Queue job " + job.status + ": " + job.src +
               " — " + job.detail +
               " (retry resumes completed stages) — continuing with the rest of the queue.", "err");
      } else if (!exists(job.out + "/manifest.json")) {
        job.status = "failed";
        job.detail = "finished without manifest.json in " + job.out;
        status("Generation finished without manifest.json in " +
               job.out + " — NOT done, continuing the queue. " +
               "Engine output:\n" +
               String(tail || "").split("\n").slice(-6).join("\n"),
               "err");
      } else {
        job.status = "done"; job.detail = job.out;
        setJobDir(job.out);
        var genInfo = jobMonitorInfo(job.out, readManifest(job.out));
        status("Passes generated in " + job.out + " · " +
               cutNote(genInfo.cuts) +
               (genInfo.sheetPath
                 ? " · pass monitor: " + genInfo.sheetPath : ""),
               "ok");
        if (job.autoImport) importJob(job.out, false);
      }
      renderQueue();
      pumpQueue();  // continue on failure/cancel, always
    });
}
$("queueAddCurrent").addEventListener("click", function () {
  saveRemembered();
  var src = expandHome($("src").value.trim());
  if (!src) {
    status("Pick a source clip first (Browse or selected clip).",
           "err"); return; }
  if (enqueueSource(src, state.selStart, state.selEnd) &&
      state.queueRunning)
    status("Queued — it will run after the current job.", "ok");
});
$("queueAddFiles").addEventListener("click", function () {
  saveRemembered();
  host("amvfxPickFiles", {}, function (res) {
    var raw = hostResult(res); if (raw === null) return;
    var files;
    try { files = JSON.parse(raw); }
    catch (e) {
      status("Multi-file picker reply unreadable: " + raw, "err");
      return; }
    if (!Array.isArray(files) || !files.length) return;  // cancelled
    var added = 0;
    files.forEach(function (f) {
      if (typeof f === "string" && f &&
          enqueueSource(expandHome(f), -1, -1, true)) added++;
    });
    status(added + " file(s) added to the batch queue (" +
           queueCounts(state.queue).queued +
           " waiting). Press Generate Passes to run it.", "ok");
    renderQueue();
  });
});
$("queueCancel").addEventListener("click", function () {
  var job = null;
  state.queue.forEach(function (j) {
    if (j.status === "running") job = j; });
  if (!job) { status("No queue job is running."); return; }
  job.cancelRequested = true;
  if (cancelEngine())
    status("Cancelling current queue job: " + job.src + "…");
  else status("Current queue job is not cancellable right now.",
              "err");
});
$("queueClear").addEventListener("click", function () {
  state.queue = state.queue.filter(function (j) {
    return j.status === "queued" || j.status === "running"; });
  renderQueue();
});
$("gen").addEventListener("click", function () {
  saveRemembered();  // typed-but-not-committed fields count too
  var src = expandHome($("src").value.trim());
  var hasQueued = queueCounts(state.queue).queued > 0;
  if (!src && !hasQueued && !state.queueRunning) {
    status("Pick a source clip first (Browse or selected clip).",
           "err"); return; }
  if (src) {
    /* Refresh a queued-but-not-running job's settings snapshot:
     * switching to Quality then Generate used to run the old
     * Balanced snapshot silently. */
    state.queue.forEach(function (j) {
      if (j.src === src && j.status === "queued") {
        var fresh = makeQueueJob(src, state.selStart, state.selEnd);
        if (!fresh.error) {
          j.profile = fresh.profile;
          j.speedProfile = fresh.speedProfile;
          j.passes = fresh.passes;
          j.autoImport = fresh.autoImport;
        }
      }
    });
  }
  if (src && !queueHasActive(src)) {
    /* Enqueue the current source, then run the whole queue. While
     * a job runs this queues instead of busy-rejecting. A bad
     * current source is named and not queued; already-queued
     * jobs still run. */
    enqueueSource(src, state.selStart, state.selEnd, hasQueued);
  }
  pumpQueue();
});
renderQueue();

/* ---------- system check (Generate tab) ----------
 * Runs the engine CLI (system-check --json --app-dir <install>)
 * and renders its rows. Exit 1 means warn/error rows exist -- the
 * JSON is still the report, so it is accepted and parsed; only a
 * missing/unparseable report is a failure. The headline honours
 * the engine status (ok only when no warn/error rows), verdicts
 * (lite/gpu x speed profile ready / needs X) render first. */
function renderSystemCheck(report) {
  var box = $("systemCheckResults");
  box.innerHTML = "";
  function line(text, cls) {
    var div = document.createElement("div");
    if (cls) div.className = cls;
    div.textContent = text;
    box.appendChild(div);
  }
  var status = report.status || (report.ok ? "ok" : "warn");
  line(status === "ok"
         ? "System Check: OK — everything ready."
         : status === "error"
           ? "System Check: ERRORS — see [error] rows below."
           : "System Check: WARNINGS — not everything is ready; " +
             "see [warn] rows below.",
       "hint");
  (report.verdicts || []).forEach(function (v) {
    line(v.profile + "/" + v.speed_profile + ": " +
         (v.ready ? "ready"
                  : "needs " + (v.needs || []).join("; ")),
         "hint");
  });
  (report.rows || []).forEach(function (r) {
    line("[" + r.status + "] " + r.name + ": " + r.detail +
         (r.fix ? " -> " + r.fix : ""), "hint");
  });
}
$("systemCheck").addEventListener("click", function () {
  var btn = $("systemCheck");
  if (btn.disabled) return;
  btn.disabled = true;
  var dir = expandHome($("amvfxDir").value.trim());
  runEngine(["-m", "amvfx", "system-check", "--json",
             "--app-dir", dir],
    "Running System Check", function (err, tail) {
      btn.disabled = false;
      var report = null;
      var text = String(tail || "");
      var start = text.indexOf("{"), end = text.lastIndexOf("}");
      if (start >= 0 && end > start) {
        try { report = JSON.parse(text.slice(start, end + 1)); }
        catch (e) { report = null; }
      }
      if (!report || !Array.isArray(report.rows)) {
        status("System Check failed: " +
               (err ? err.message
                    : "no readable report from the engine") +
               " Check the install folder and Python field, " +
               "then retry.", "err");
        return;
      }
      renderSystemCheck(report);
      status(report.ok
               ? "System Check: OK — everything ready."
               : "System Check: " + (report.status || "warn") +
                 " — see the rows under System Check.",
             report.ok ? "ok" : "err");
    }, { maxTail: 262144, acceptCodes: [1], quiet: true });
});

/* ---------- import / library ---------- */
/* Output Module modes: sequence (png/jpg/tif), per-pass video
 * (mp4/mov/webm/mkv/avi) or multi-layer EXR — the old PNG-or-.mp4 scan
 * reported ProRes/VP9/JPEG/TIFF/EXR jobs as "no passes". */
/* Sequence frames are frame_<number>.<ext> only (host audit
 * #4): any *.png in a pass folder (contact sheet/preview/stray)
 * used to count as a frame, and lexicographic sort put
 * frame_10000 before frame_9999 in previews/frame counts. */
var SEQ_RE = /^frame_\d+\.(png|jpe?g|tiff?|exr)$/i;
function naturalCompare(a, b) {
  var an = String(a), bn = String(b), ai = 0, bi = 0;
  while (ai < an.length && bi < bn.length) {
    var ac = an.charAt(ai), bc = bn.charAt(bi);
    if (ac >= "0" && ac <= "9" && bc >= "0" && bc <= "9") {
      var as = ai, bs = bi;
      while (ai < an.length && an.charAt(ai) >= "0" &&
             an.charAt(ai) <= "9") ai++;
      while (bi < bn.length && bn.charAt(bi) >= "0" &&
             bn.charAt(bi) <= "9") bi++;
      var anum = an.slice(as, ai).replace(/^0+/, "");
      var bnum = bn.slice(bs, bi).replace(/^0+/, "");
      if (anum.length !== bnum.length)
        return anum.length < bnum.length ? -1 : 1;
      if (anum !== bnum) return anum < bnum ? -1 : 1;
    } else {
      if (ac !== bc) return ac < bc ? -1 : 1;
      ai++; bi++;
    }
  }
  if (ai < an.length) return 1;
  if (bi < bn.length) return -1;
  return an < bn ? -1 : (an > bn ? 1 : 0);
}
var VID_EXTS = ["mp4", "mov", "webm", "mkv", "avi"];
function readManifest(jobDir) {
  try {
    return JSON.parse(node.fs.readFileSync(jobDir + "/manifest.json", "utf8"));
  } catch (e) { return null; }
}
/* Pass monitor + scene cuts from the manifest: the contact
 * sheet (basename only, verified non-empty inside the job
 * folder -- a crafted manifest must not point the panel
 * elsewhere) and the hard-cut frame list. */
function jobMonitorInfo(jobDir, manifest) {
  var cuts = (manifest && Array.isArray(manifest.scene_cuts))
    ? manifest.scene_cuts.filter(function (c) {
        return typeof c === "number" && isFinite(c) && c >= 0; })
    : [];
  var sheet = manifest && manifest.contact_sheet;
  var name = sheet && typeof sheet.file === "string"
    ? sheet.file : "";
  var path = "";
  if (name && name.indexOf("/") < 0 && name.indexOf("\\") < 0 &&
      nonEmptyFile(jobDir + "/" + name))
    path = jobDir + "/" + name;
  else if (nonEmptyFile(jobDir + "/contact_sheet.png"))
    path = jobDir + "/contact_sheet.png";
  return { cuts: cuts, sheetPath: path, sheet: sheet || null };
}
function cutNote(cuts) {
  return cuts.length
    ? cuts.length + " scene cut(s) at frame(s) " +
      cuts.slice(0, 12).join(", ")
    : "no scene cuts";
}
function seqFiles(dir) {
  try {
    return node.fs.readdirSync(dir)
      .filter(function (f) { return SEQ_RE.test(f); })
      .sort(naturalCompare);
  } catch (e) { return []; }
}
/* Declared-format scan (host_layout parity): when manifest.json
 * declares an exclusive output mode, only that format counts --
 * stale frames/movies from an earlier export in another format
 * used to light up pass tags (and pass the import gate) for
 * passes the current job does not contain. No usable manifest
 * (legacy job) falls back to whatever is on disk. */
var IMAGE_EXTS = { png: ".png", jpeg: ".jpg", jpg: ".jpg",
                   tiff: ".tif", tif: ".tif" };
function declaredExt(imageFormat) {
  return IMAGE_EXTS[String(imageFormat || "").toLowerCase()] || ".png";
}
function nonEmptyFile(path) {
  try { return node.fs.statSync(path).size > 0; }
  catch (e) { return false; }
}
function declaredSeq(jobDir, name, ext) {
  var re = new RegExp("^frame_\\d+" +
    ext.replace(".", "\\.") + "$", "i");
  try {
    return node.fs.readdirSync(jobDir + "/" + name).some(function (f) {
      return re.test(f) && nonEmptyFile(jobDir + "/" + name + "/" + f);
    });
  } catch (e) { return false; }
}
function passMovie(jobDir, name, manifest) {
  var exports = (manifest && manifest.exports) || {};
  var mode = String(exports.output_mode || "").toLowerCase();
  if (manifest && mode && mode !== "video") return "";  // stale movie
  var declared = Array.isArray(exports.video_files)
    ? exports.video_files : [];
  for (var i = 0; i < declared.length; i++) {
    var fn = declared[i];
    // Declared names only, basename only: a crafted manifest must
    // not point the panel outside the job folder.
    if (typeof fn !== "string" || fn.indexOf("/") >= 0 ||
        fn.indexOf("\\") >= 0) continue;
    if (fn.indexOf(name + ".") === 0 &&
        VID_EXTS.indexOf(fn.slice(name.length + 1).toLowerCase()) >= 0 &&
        nonEmptyFile(jobDir + "/" + fn))
      return jobDir + "/" + fn;
  }
  if (manifest && mode === "video") return "";  // undeclared container
  for (var j = 0; j < VID_EXTS.length; j++) {
    var p = jobDir + "/" + name + "." + VID_EXTS[j];
    if (nonEmptyFile(p)) return p;
  }
  return "";
}
function scanRelit(jobDir) {
  var rec = null;
  try {
    rec = JSON.parse(node.fs.readFileSync(
      jobDir + "/relight_settings.json", "utf8"));
  } catch (e) { rec = null; }
  var rmode = String((rec && rec.output_mode) || "").toLowerCase();
  if (rmode === "sequence")
    return declaredSeq(jobDir, "relit", declaredExt(rec.image_format));
  if (rmode === "video") {
    var container = String(rec.video_container || "").toLowerCase();
    return VID_EXTS.indexOf(container) >= 0 &&
      nonEmptyFile(jobDir + "/relit." + container);
  }
  // No/invalid record: legacy relit, whatever format is on disk.
  return seqFiles(jobDir + "/relit").length > 0 ||
    !!passMovie(jobDir, "relit", null);
}
function scanPasses(jobDir) {
  var found = [];
  if (!node || !jobDir) return found;
  var manifest = readManifest(jobDir);
  var exports = (manifest && manifest.exports) || {};
  var mode = String(exports.output_mode || "").toLowerCase();
  var declared = (manifest && Array.isArray(manifest.passes))
    ? PASSES.filter(function (p) {
        return manifest.passes.indexOf(p) >= 0; })
    : null;
  if (manifest && mode === "sequence") {
    var ext = declaredExt(exports.image_format);
    (declared || PASSES).forEach(function (name) {
      if (declaredSeq(jobDir, name, ext)) found.push(name);
    });
  } else if (manifest && mode === "video") {
    (declared || PASSES).forEach(function (name) {
      if (passMovie(jobDir, name, manifest)) found.push(name);
    });
  } else if (manifest && mode === "exr") {
    // Passes live as layers in exr/; stale per-pass folders or
    // movies from an earlier export are not this job's passes.
  } else {
    PASSES.forEach(function (name) {
      try {
        if (seqFiles(jobDir + "/" + name).length ||
            passMovie(jobDir, name, null))
          found.push(name);
      } catch (e) {}
    });
  }
  if (scanRelit(jobDir)) found.push("relit");
  var exrDeclared = mode === "exr" || exports.exr_companion ||
    exports.multilayer_exr || !manifest || !mode;
  if (exrDeclared && declaredSeq(jobDir, "exr", ".exr"))
    found.push("exr");
  return found;
}
function setJobDir(p) {
  state.jobDir = p || "";
  if (p) localStorage.setItem("amvfxJobDir", p);
  if (p) $("jobDir").value = p;
  var found = scanPasses(p);
  $("passList").innerHTML = PASSES.concat(["relit", "exr"])
    .map(function (name) {
    return '<span class="passTag' + (found.indexOf(name) >= 0 ? " found" : "") +
           '">' + name + "</span>";
  }).join("");
  state.frameCount = 0;
  var monitor = $("jobMonitor");
  if (monitor) monitor.classList.add("hidden");
  if (node && p) {
    var manifest = readManifest(p);
    state.frameCount = (manifest && manifest.frames) ||
      seqFiles(p + "/source").length ||
      seqFiles(p + "/exr").length;
    var info = jobMonitorInfo(p, manifest);
    if (monitor && (info.sheetPath || info.cuts.length)) {
      var noted = [];
      var sheet = info.sheet || {};
      if (Array.isArray(sheet.missing_passes) &&
          sheet.missing_passes.length)
        noted.push("missing: " + sheet.missing_passes.join(", "));
      if (Array.isArray(sheet.empty_passes) &&
          sheet.empty_passes.length)
        noted.push("empty (all-zero): " +
                   sheet.empty_passes.join(", "));
      $("jobMonitorCaption").textContent =
        (info.sheetPath
          ? "Pass monitor: " + info.sheetPath + " · " : "") +
        cutNote(info.cuts) +
        (noted.length ? " · " + noted.join("; ") : "");
      var img = $("jobMonitorImg");
      if (info.sheetPath) {
        img.src = fileUrl(info.sheetPath) + "?t=" + Date.now();
        img.parentNode.classList.remove("hidden");
      } else {
        img.removeAttribute("src");
        img.parentNode.classList.add("hidden");
      }
      monitor.classList.remove("hidden");
    }
  }
  $("frameScrub").max = Math.max(0, state.frameCount - 1);
  state.frame = Math.min(state.frame, Math.max(0, state.frameCount - 1));
  updateFrameLabel();
  refreshRevertButton();
  return found;
}
function ensureJobDir(cb, onFail) {
  var dir = state.jobDir || $("jobDir").value.trim() ||
            localStorage.getItem("amvfxJobDir") || "";
  if (dir && scanPasses(dir).length) { setJobDir(dir); cb(dir); return; }
  status("No generated job yet — pick the passes folder (…_amvfx).");
  host("amvfxPickFolder", {}, function (res) {
    var p = hostResult(res);
    if (p === null || !p) { if (onFail) onFail(); return; }
    setJobDir(p); cb(p);
  });
}
function setImportBusy(busy) {
  state.importBusy = busy;
  ["imp", "impRelight", "relBuild", "splitScenes",
   "rejoinScenes", "zstack", "readCompLights", "buildRig",
   "buildTimelineComp"].forEach(function (id) {
    var el = $(id); if (el) el.disabled = busy;
  });
}
function importJob(jobDir, relightComp) {
  /* Busy guard for the whole import (picker included): the host
   * import is async, so a double-click used to run it twice and
   * build duplicate comps. The guard clears on every exit --
   * picker cancelled, no passes, host error, success. */
  if (state.importBusy) {
    status("An import is already running — wait for it to finish " +
           "before importing again (a second click would duplicate " +
           "the comp).", "err"); return;
  }
  setImportBusy(true);
  function done() { setImportBusy(false); }
  (function run(dir) {
    if (!dir) {
      ensureJobDir(function (d) { run(d); }, done);
      return;
    }
    var found = scanPasses(dir);
    if (!found.length) {
      done();
      status("No passes found in “" + dir + "”. Expected subfolders like " +
             "source/ alpha/ depth/, per-pass movies (.mp4/.mov/.webm/.mkv/.avi) " +
             "or an exr/ sequence. Generate passes first, or pick the " +
             "…_amvfx folder.", "err"); return;
    }
    status("Importing " + found.join(", ") + "…");
    host(relightComp ? "amvfxImportRelightJson" : "amvfxImportFolderJson",
         { jobDir: dir, settings: relightSettings() }, function (res) {
      done();
      var name = hostResult(res); if (name === null) return;
      status("Imported into comp “" + name + "”." +
             (relightComp
               ? " Source is on top; other passes are disabled" +
                 " guides and the controls null is record only" +
                 " (re-render to change the look)."
               : " Source is on top; other passes are disabled" +
                 " guide layers."), "ok");
    });
  })(jobDir);
}
$("imp").addEventListener("click", function () {
  importJob($("jobDir").value.trim(), false); });
$("impRelight").addEventListener("click", function () {
  importJob($("jobDir").value.trim(), true); });
/* Split/Rejoin scenes: the host reads manifest scene_cuts and
 * guards the no-cuts case by name before creating anything;
 * the panel only needs the job folder and the busy guard. */
function sceneAction(action) {
  if (state.importBusy) {
    status("An import is already running — wait for it to finish " +
           "before splitting/rejoining scenes.", "err"); return;
  }
  setImportBusy(true);
  function done() { setImportBusy(false); }
  (function run(dir) {
    if (!dir) {
      ensureJobDir(function (d) { run(d); }, done);
      return;
    }
    status(action === "split" ? "Splitting scenes…"
                              : "Rejoining scenes…");
    host(action === "split" ? "amvfxSplitScenesJson"
                            : "amvfxRejoinScenesJson",
         { jobDir: dir }, function (res) {
      done();
      var msg = hostResult(res); if (msg === null) return;
      status(msg + ".", "ok");
    });
  })($("jobDir").value.trim() || state.jobDir || "");
}
$("splitScenes").addEventListener("click", function () {
  sceneAction("split"); });
$("rejoinScenes").addEventListener("click", function () {
  sceneAction("rejoin"); });
$("zstack").addEventListener("click", function () {
  if (state.importBusy || state.busy) {
    status("Another AMVFX job is running — wait, then Z-Stack.",
           "err"); return;
  }
  var dir = $("jobDir").value.trim() || state.jobDir || "";
  if (!dir) { status("Pick a passes folder first.", "err"); return; }
  runEngine(["-m", "amvfx", "zstack", dir, "--layers", "6"],
    "Exporting Z-Stack depth bands", function (err) {
      if (err) return;
      setImportBusy(true);
      host("amvfxBuildZStackJson", { jobDir: dir }, function (res) {
        setImportBusy(false);
        var msg = hostResult(res); if (msg === null) return;
        status(msg + ".", "ok");
      });
    });
});
$("zstackV2").addEventListener("click", function () {
  if (state.importBusy || state.busy) {
    status("Another AMVFX job is running — wait, then Z-Stack v2.",
           "err"); return;
  }
  var dir = $("jobDir").value.trim() || state.jobDir || "";
  if (!dir) { status("Pick a passes folder first.", "err"); return; }
  runEngine(["-m", "amvfx", "depth-mesh", dir],
    "Exporting depth mesh (WIP)", function (err) {
      if (err) return;
      runEngine(["-m", "amvfx", "zstack", dir, "--layers", "6"],
        "Exporting Z-Stack depth bands", function (err2) {
          if (err2) return;
          setImportBusy(true);
          host("amvfxBuildZStackV2Json", { jobDir: dir },
               function (res) {
            setImportBusy(false);
            var msg = hostResult(res); if (msg === null) return;
            status(msg + ".", "ok");
          });
        });
    });
});
$("openStudio1").addEventListener("click", function () { showTab("studio"); });
$("openLibraryFromTimeline").addEventListener("click", function () { showTab("library"); });
$("openStudio2").addEventListener("click", function () {
  setJobDir($("jobDir").value.trim()); showTab("studio"); });

function loadLibrary() {
  var grid = $("libraryGrid"); grid.innerHTML = "";
  if (!node) { grid.innerHTML = '<p class="hint">Node unavailable.</p>'; return; }
  var histPath = node.os.homedir() + "/.amvfx/history.json";
  var entries = [];
  try { entries = JSON.parse(node.fs.readFileSync(histPath, "utf8")); }
  catch (e) {}
  if (!Array.isArray(entries) || !entries.length) {
    grid.innerHTML = '<p class="hint">No generated jobs yet. Generate ' +
      'passes and they will appear here with previews.</p>'; return;
  }
  entries.slice().reverse().forEach(function (en) {
    if (!en || !en.output) return;
    var card = document.createElement("div"); card.className = "libCard";
    var manifest = readManifest(en.output);
    var vid = passMovie(en.output, "source", manifest);
    var thumb = "";
    ["relit", "source"].forEach(function (d) {
      if (thumb) return;
      var files = seqFiles(en.output + "/" + d)
        .filter(function (f) { return !/\.exr$/i.test(f); });
      if (files.length) thumb = en.output + "/" + d + "/" + files[0];
    });
    var media = vid
      ? '<video muted loop preload="metadata" src="' + fileUrl(vid) + '"></video>'
      : thumb ? '<img src="' + fileUrl(thumb) + '">'
      : '<div class="libNoThumb">EXR job</div>';
    card.innerHTML = media + '<div class="libMeta"><b></b><span></span></div>';
    card.querySelector("b").textContent = en.input || en.output;
    var mode = manifest && manifest.exports &&
               manifest.exports.output_mode;
    var libInfo = jobMonitorInfo(en.output, manifest);
    card.querySelector("span").textContent =
      (en.frames || (manifest && manifest.frames) || "?") + " frames · " +
      (en.resolution || "") + (mode ? " · " + mode : "") + " · " +
      String(en.time || "").slice(0, 10) +
      (libInfo.cuts.length
        ? " · " + libInfo.cuts.length + " scene cut(s)" : "") +
      (libInfo.sheetPath ? " · contact sheet" : "");
    var v = card.querySelector("video");
    if (v) { card.addEventListener("mouseenter", function () { v.play(); });
             card.addEventListener("mouseleave", function () { v.pause(); }); }
    card.addEventListener("click", function () {
      setJobDir(en.output); showTab("studio");
      status("Loaded job " + en.output, "ok");
    });
    grid.appendChild(card);
  });
}
$("refreshLib").addEventListener("click", loadLibrary);

/* ---------- timeline library + transfer to AE (v0.254.0) ----
 * Saved timelines live in <user dir>/timelines (AMVFX_USER_DIR
 * respected, else ~/.amvfx/timelines), one JSON per entry --
 * the same folder the desktop studio saves to. Import to AE
 * hands the timeline document to the host builder
 * (amvfxBuildTimelineJson); the status line reports exactly
 * what the host built/skipped/approximated, never a blanket
 * success. */
function amvfxUserDir() {
  if (typeof process !== "undefined" && process.env &&
      process.env.AMVFX_USER_DIR)
    return process.env.AMVFX_USER_DIR;
  return node ? node.os.homedir() + "/.amvfx" : "";
}
function readTimelineFile(path) {
  var data = JSON.parse(node.fs.readFileSync(path, "utf8"));
  var tl = (data && data.timeline &&
            data.kind !== "amvfx-timeline")
    ? data.timeline : data;
  if (!tl || tl.kind !== "amvfx-timeline")
    throw new Error(path + " is not an amvfx-timeline document");
  return { timeline: tl, metadata: (data && data.metadata) || {} };
}
function importTimelineToAe(tl, label) {
  if (state.importBusy) {
    status("An import is already running — wait for it to " +
           "finish before importing a timeline (a second " +
           "click would duplicate the comp).", "err");
    return;
  }
  setImportBusy(true);
  status("Building timeline comp in After Effects from " +
         label + "…");
  host("amvfxBuildTimelineJson", { timeline: tl },
       function (res) {
    setImportBusy(false);
    var msg = hostResult(res); if (msg === null) return;
    status(msg, "ok");
  });
}
function loadTimelineLibrary() {
  var grid = $("timelineLibraryGrid");
  var note = $("timelineLibraryStatus");
  if (!grid) return;
  grid.innerHTML = "";
  if (!node) {
    grid.innerHTML = '<p class="hint">Node unavailable — ' +
      'the timeline library cannot be read.</p>';
    return;
  }
  var dir = amvfxUserDir() + "/timelines";
  var names = [];
  try { names = node.fs.readdirSync(dir); } catch (e) {}
  var entries = [], corrupt = [];
  names.filter(function (n) { return /\.json$/i.test(n); })
    .sort().forEach(function (name) {
      try {
        var got = readTimelineFile(dir + "/" + name);
        entries.push({ file: name, timeline: got.timeline,
                       metadata: got.metadata });
      } catch (e) {
        corrupt.push(name + ": " + e.message);
      }
    });
  entries.sort(function (a, b) {
    return String(b.metadata.saved_at || "")
      .localeCompare(String(a.metadata.saved_at || ""));
  });
  if (!entries.length)
    grid.innerHTML = '<p class="hint">No saved timelines in ' +
      dir + ' yet — save one from the desktop studio ' +
      '(Save to Library) and it will appear here.</p>';
  entries.forEach(function (entry) {
    var tl = entry.timeline, meta = entry.metadata;
    var card = document.createElement("div");
    card.className = "libCard";
    card.innerHTML = '<div class="libMeta"><b></b>' +
      '<span></span></div>';
    card.querySelector("b").textContent =
      meta.name || tl.name || entry.file;
    card.querySelector("span").textContent =
      (tl.frames || "?") + " frames · " +
      (tl.fps || "?") + " fps · " +
      ((tl.layers || []).length) + " layer(s)" +
      (meta.saved_at
        ? " · " + String(meta.saved_at).slice(0, 10) : "") +
      (tl.job_dir ? " · job " + tl.job_dir : "");
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost slim";
    btn.textContent = "Import to AE";
    btn.addEventListener("click", function () {
      importTimelineToAe(tl,
        "saved timeline \u201c" +
        (meta.name || tl.name || entry.file) + "\u201d");
    });
    card.appendChild(btn);
    grid.appendChild(card);
  });
  if (note)
    note.textContent = corrupt.length
      ? "Corrupt library entr" +
        (corrupt.length === 1 ? "y" : "ies") +
        " skipped: " + corrupt.join("; ")
      : (entries.length
          ? entries.length + " saved timeline(s) in " + dir
          : "");
}
$("refreshTimelineLib").addEventListener("click",
                                         loadTimelineLibrary);
/* Build timeline comp from the current job: an existing
 * amvfx_timeline.json in the job folder wins (it is the edit
 * the user saved); otherwise the engine builds one from the
 * manifest (python -m amvfx timeline build) into a temp file.
 * Either way the host builder does the AE work and its status
 * (created/skipped/approximated) is shown verbatim. */
function buildTimelineComp() {
  if (state.importBusy || state.busy) {
    status("Another AMVFX job is running — wait, then build " +
           "the timeline comp.", "err");
    return;
  }
  var dir = $("jobDir").value.trim() || state.jobDir || "";
  if (!dir) {
    status("Pick a passes folder first — Build timeline comp " +
           "needs the current job.", "err");
    return;
  }
  if (!node) {
    status("Node unavailable in panel — cannot read the job " +
           "timeline. Reinstall the AMVFX extension.", "err");
    return;
  }
  var jobManifest = readManifest(dir);
  if (jobManifest &&
      jobManifest.kind === "amvfx-export-pieces") {
    status(dir + " is an export-pieces folder, not a job — " +
           "import it from the Export tab.", "err");
    showTab("export");
    $("exportDir").value = dir;
    listExportPieces(dir);
    return;
  }
  var saved = [dir + "/amvfx_timeline.json",
               dir + "/timeline.json"];
  for (var i = 0; i < saved.length; i++) {
    if (exists(saved[i])) {
      try {
        var got = readTimelineFile(saved[i]);
        importTimelineToAe(got.timeline, saved[i]);
      } catch (e) {
        status("Timeline file " + saved[i] + " is unreadable: " +
               e.message + " — fix or delete it, then retry " +
               "(the engine build was not run over it).",
               "err");
      }
      return;
    }
  }
  var out = node.os.tmpdir() + "/amvfx_timeline_" +
            Date.now() + ".json";
  runEngine(["-m", "amvfx", "timeline", "build", dir,
             "-o", out],
            "Building timeline for " + dir, function (err) {
    if (err) return;
    var got;
    try { got = readTimelineFile(out); }
    catch (e) {
      status("Engine timeline build wrote no readable " +
             "timeline (" + e.message + "); nothing was " +
             "imported.", "err");
      return;
    }
    importTimelineToAe(got.timeline,
                       "engine timeline for " + dir);
  });
}
$("buildTimelineComp").addEventListener("click",
                                        buildTimelineComp);

/* ---------- export pieces -> comp (Phase 5) ----------
 * Mirrors amvfx/host_layout.pieces_to_timeline exactly: chain
 * pieces enabled bottom->top with blend/opacity, composite/
 * graded/pass/clean-plate guides below, timing = layer window
 * intersected with the export range with in_frame offset into
 * the piece media (piece frame 1 = frame_range.start; copying
 * the original start/in would double-trim). Piece paths that
 * escape the export folder are refused by name. */
var EXPORT_CHAIN_KINDS = {source: 1, pass: 1, relight: 1,
                          overlay: 1, light: 1, stage: 1};
var EXPORT_CHAIN_GROUPS = {layers: 1, overlays: 1, relit: 1,
                           stage: 1};
var EXPORT_BLENDS = {normal: 1, multiply: 1, screen: 1,
  overlay: 1, add: 1, subtract: 1, divide: 1, soft_light: 1,
  hard_light: 1, color_dodge: 1, color_burn: 1,
  linear_dodge: 1, darken: 1, lighten: 1, difference: 1};
function exportPiecesToTimeline(manifest, exportDir) {
  if (!manifest || manifest.kind !== "amvfx-export-pieces")
    throw new Error("manifest.json is not an AMVFX " +
      "export-pieces manifest; run Export layers from the " +
      "desktop Workspace first");
  var pieces = (manifest.pieces || []).filter(function (pc) {
    return pc && pc.path; });
  if (!pieces.length)
    throw new Error("export manifest lists no pieces");
  var chain = pieces.filter(function (pc) {
    return EXPORT_CHAIN_KINDS[pc.kind] &&
           EXPORT_CHAIN_GROUPS[pc.group]; });
  if (!chain.length) {
    var base = pieces.filter(function (pc) {
      return pc.kind === "composite"; })[0] || pieces[0];
    chain = [base];
  }
  var rng = manifest.frame_range || {};
  var frameStart = Math.floor(Number(rng.start) || 0);
  var frameEnd = Math.floor(Number(rng.end));
  if (!isFinite(frameEnd)) {
    var count = Math.max.apply(null, pieces.map(function (pc) {
      return Number(pc.frames) || 0; }).concat([1]));
    frameEnd = frameStart + count - 1;
  }
  if (frameEnd < frameStart) frameEnd = frameStart;
  var warnings = (manifest.warnings || []).slice();
  (manifest.skipped || []).forEach(function (sk) {
    if (sk) warnings.push("skipped " + sk.piece + ": " +
                          sk.reason); });
  if (manifest.audio && manifest.audio.note)
    warnings.push(String(manifest.audio.note));
  var ordered = pieces.filter(function (pc) {
    return chain.indexOf(pc) === -1; }).concat(chain);
  var used = {}, layers = [];
  ordered.forEach(function (pc) {
    var pid = String(pc.id || "piece"), lid = pid, n = 2;
    while (used[lid]) { lid = pid + "-" + n; n++; }
    used[lid] = 1;
    var media = String(pc.path).replace(/\\/g, "/");
    var parts = media.split("/"), stack = [], escape = false;
    parts.forEach(function (part) {
      if (part === "..") {
        if (stack.length) stack.pop(); else escape = true;
      } else if (part && part !== ".") stack.push(part);
    });
    if (escape || media.charAt(0) === "/" ||
        /^[A-Za-z]:\//.test(media)) {
      warnings.push(pid + ": piece path '" + pc.path +
        "' escapes the export folder; skipped");
      return;
    }
    if (media.slice(-15) === "/frame_%04d.png")
      media = media.slice(0, -15);
    var inChain = chain.indexOf(pc) !== -1;
    var winStart = frameStart, winEnd = frameEnd + 1;
    if (EXPORT_CHAIN_GROUPS[pc.group] &&
        pc.group !== "stage" &&
        Number(pc.duration_frames) > 0) {
      winStart = Math.max(frameStart,
                          Math.floor(Number(pc.start_frame) || 0));
      winEnd = Math.min(frameEnd + 1,
        Math.floor(Number(pc.start_frame) || 0) +
        Math.floor(Number(pc.duration_frames)));
    }
    if (winEnd <= winStart) {
      winStart = frameStart; winEnd = frameEnd + 1;
      inChain = false;
      warnings.push(pid + ": layer window lies outside the " +
                    "export range; guide layer");
    }
    var blend = String(pc.blend || "normal");
    if (!EXPORT_BLENDS[blend]) {
      warnings.push(pid + ": unknown blend '" + blend +
                    "'; normal");
      blend = "normal";
    }
    var opacity = Number(pc.opacity);
    if (!isFinite(opacity)) opacity = 100;
    opacity = Math.max(0, Math.min(100, opacity));
    (pc.notes || []).forEach(function (note) {
      warnings.push(pid + ": " + note); });
    layers.push({
      id: lid, name: String(pc.name || pid),
      kind: inChain ? "source" : "pass",
      media: media, "pass": null,
      start_frame: winStart,
      in_frame: winStart - frameStart,
      duration_frames: winEnd - winStart,
      enabled: inChain, guide: !inChain,
      blend: blend, opacity: opacity,
      effects: [], relight_settings: null,
      keyframes: [], transition_in: null});
  });
  if (!layers.length)
    throw new Error("no usable pieces (every piece path " +
                    "escaped the export folder)");
  return {
    kind: "amvfx-timeline", schema: 1,
    name: String(manifest.timeline ||
      exportDir.replace(/[\\/]+$/, "").split(/[\\/]/).pop() ||
      "export pieces"),
    job_dir: exportDir,
    fps: Number(manifest.fps) || 24,
    frames: frameEnd + 1,
    width: Math.floor(Number(manifest.width) ||
                      Number(pieces[0].width) || 0),
    height: Math.floor(Number(manifest.height) ||
                       Number(pieces[0].height) || 0),
    scene_cuts: [], markers: [], layers: layers, lights: [],
    ambient: {color: "#8899bb", intensity: 0},
    relight_settings: null, warnings: warnings, missing: []};
}
function readExportManifest(dir) {
  if (!node)
    throw new Error("Node unavailable in panel — cannot read " +
      "the export folder. Reinstall the AMVFX extension.");
  var path = dir + "/manifest.json";
  var data;
  try {
    data = JSON.parse(node.fs.readFileSync(path, "utf8"));
  } catch (e) {
    throw new Error(path + " is unreadable (" + e.message +
      "); pick the folder Export layers wrote");
  }
  if (!data || data.kind !== "amvfx-export-pieces")
    throw new Error(path + " is not an AMVFX export-pieces " +
      "manifest (a job folder belongs in the Timeline tab); " +
      "run Export layers from the desktop Workspace first");
  return data;
}
function listExportPieces(dir) {
  var box = $("exportPieceList");
  if (!box) return;
  var manifest;
  try { manifest = readExportManifest(dir); }
  catch (e) {
    box.innerHTML = "";
    var p = document.createElement("p");
    p.className = "hint"; p.textContent = e.message;
    box.appendChild(p);
    return;
  }
  var tl = exportPiecesToTimeline(manifest, dir);
  box.innerHTML = "";
  tl.layers.slice().reverse().forEach(function (layer) {
    var row = document.createElement("div");
    row.className = "passRow";
    row.textContent = layer.name + " · " +
      (layer.guide ? "guide" : layer.blend + " " +
       layer.opacity + "%") + " · frames " +
      layer.start_frame + "–" +
      (layer.start_frame + layer.duration_frames - 1);
    box.appendChild(row);
  });
  if (tl.warnings.length) {
    var note = document.createElement("p");
    note.className = "hint";
    note.textContent = tl.warnings.join("; ");
    box.appendChild(note);
  }
}
$("pickExport").addEventListener("click", function () {
  pick("folder", "exportDir", function (p) {
    listExportPieces(p); }); });
$("exportDir").addEventListener("change", function () {
  var dir = $("exportDir").value.trim();
  if (dir) listExportPieces(dir);
});
$("importPieces").addEventListener("click", function () {
  var dir = $("exportDir").value.trim();
  if (!dir) {
    status("Pick an export pieces folder first.", "err");
    return;
  }
  var tl;
  try {
    tl = exportPiecesToTimeline(readExportManifest(dir), dir);
  } catch (e) {
    status(e.message, "err");
    return;
  }
  importTimelineToAe(tl, "export pieces in " + dir);
});

/* ---------- relight studio ---------- */
function relightSettings() {
  var s = { style: $("relStyle").value, lights: state.lights,
            ambient_color: ($("ambientColor") || {}).value ||
              state.ambientColor || "#8899bb" };
  LOOK.forEach(function (l) { s[l[0]] = look[l[0]]; });
  s.gobo_pattern = ($("goboPattern") || {}).value || "none";
  s.gobo_image = (($("goboImage") || {}).value || "").trim();
  s.shadow_tint = ($("shadowTint") || {}).value || "#3355aa";
  return s;
}
/* The preset dropdown used to be decorative: render/preview always
 * sent the slider settings, so picking "Sunset" (or clicking its
 * preview thumbnail, which claimed "Preset applied") changed
 * nothing. Now a chosen preset IS the settings -- preview asks the
 * engine for the preset and render passes --preset (never both:
 * the CLI lets --settings override --preset entirely) -- and any
 * manual light/look/style edit drops back to Custom so what is on
 * screen is always what renders. */
function activePreset() { return $("relPreset").value || ""; }
function markCustom() {
  if (activePreset()) {
    $("relPreset").value = "";
    status("Custom settings — preset cleared by your edit.");
  }
  saveRemembered();
}
function updateFrameLabel() {
  $("frameLabel").textContent = state.frameCount
    ? "frame " + (state.frame + 1) + " / " + state.frameCount : "frame –";
  $("frameScrub").value = state.frame;
}
var previewTimer = null, previewSeq = 0, previewChild = null;
function refreshStage(keepHandles) {
  // keepHandles during a light drag: renderHandles rebuilds every
  // handle element, destroying the one holding pointer capture --
  // the drag died after its first move step. The dragged handle is
  // already repositioned by the move handler itself.
  if (!keepHandles) renderHandles();
  if (!state.jobDir || !state.frameCount) {
    $("stageEmpty").classList.remove("hidden");
    $("stageImg").removeAttribute("src"); return;
  }
  $("stageEmpty").classList.add("hidden");
  clearTimeout(previewTimer);
  previewTimer = setTimeout(renderPreview, 180);
}
function renderPreview() {
  if (!node || !state.jobDir) return;
  var seq = ++previewSeq;
  var dir = expandHome($("amvfxDir").value.trim());
  var code = "import json,sys; sys.path.insert(0, sys.argv[1]);" +
    "from amvfx.desktop_api import relight_frame_preview;" +
    "print(json.dumps(relight_frame_preview(json.loads(sys.argv[2]))))";
  var payload = JSON.stringify(activePreset()
    ? { job_dir: state.jobDir, frame: state.frame,
        preset: activePreset() }
    : { job_dir: state.jobDir, frame: state.frame,
        settings: relightSettings() });
  // Kill the superseded preview: seq only dropped its RESULT,
  // while every drag step spawned another Python writing the same
  // relit_preview.png -- the image shown could be an older frame's
  // render that finished last, and the processes piled up.
  if (previewChild) { try { previewChild.kill(); } catch (e0) {} }
  var child;
  try { child = node.cp.spawn(pythonCmd(), ["-c", code, dir, payload],
                              { cwd: dir, windowsHide: true }); }
  catch (e) {
    status("Live preview failed to start Python (“" + pythonCmd() +
           "”): " + e.message + ". Set the Python field (Generate " +
           "tab) to your AMVFX venv python.", "err"); return; }
  previewChild = child;
  var out = "", err = "", settled = false;
  function showSourceFrame() {
    var srcFiles = seqFiles(state.jobDir + "/source");
    if (srcFiles.length)
      $("stageImg").src = fileUrl(state.jobDir + "/source/" +
        srcFiles[Math.min(state.frame, srcFiles.length - 1)]);
  }
  child.stdout.on("data", function (d) { out += d; });
  child.stderr.on("data", function (d) { err += d; });
  /* Spawn failure (python not found) fires 'error', not a nonzero
   * 'close' the panel can rely on: without this listener the
   * preview silently froze on the last frame with no fix named.
   * 'error' and 'close' can both fire -- settle exactly once. */
  child.on("error", function (e) {
    if (settled) return; settled = true;
    if (previewChild === child) previewChild = null;
    if (seq !== previewSeq) return;
    status("Live preview failed to start Python (“" + pythonCmd() +
           "”): " + e.message + ". Set the Python field (Generate " +
           "tab) to your AMVFX venv python (showing source frame).",
           "err");
    showSourceFrame();
  });
  child.on("close", function (code2) {
    if (settled) return; settled = true;
    if (previewChild === child) previewChild = null;
    if (seq !== previewSeq) return;  // a newer drag superseded this
    if (code2 !== 0) {
      status("Live preview failed: " +
        (err.split("\n").filter(Boolean).pop() || "engine error") +
        " (showing source frame)", "err");
      showSourceFrame();
      return;
    }
    try {
      var info = JSON.parse(out.trim().split("\n").pop());
      $("stageImg").src = fileUrl(info.path) + "?t=" + Date.now();
    } catch (e) { status("Preview reply unreadable.", "err"); }
  });
}
$("frameScrub").addEventListener("input", function () {
  state.frame = +$("frameScrub").value; updateFrameLabel(); refreshStage(); });
$("framePrev").addEventListener("click", function () {
  state.frame = Math.max(0, state.frame - 1); updateFrameLabel(); refreshStage(); });
$("frameNext").addEventListener("click", function () {
  state.frame = Math.min(Math.max(0, state.frameCount - 1), state.frame + 1);
  updateFrameLabel(); refreshStage(); });

/* Light handles: x -> azimuth, y -> elevation. Pure helpers
 * (no DOM, no closure state) so tests can extract and eval them.
 * handlePos projects azimuth/elevation to handle-centre percent
 * of the stage rect; lightFromHandlePos is its inverse. */
function handlePos(light) {
  return { x: 50 + 42 * Math.sin(light.azimuth * Math.PI / 180),
           y: 50 - 42 * Math.sin(light.elevation * Math.PI / 180) };
}
/* Invert handlePos. sin(azimuth) alone cannot tell front
 * (cos > 0, azimuth -90..90) from back (cos < 0, 90..270), so
 * the branch is chosen by continuity from the light's current
 * azimuth: the handle then tracks the pointer 1:1 on either
 * hemisphere instead of snapping a back light to the front.
 * Dragging through an extreme (x = 8% or 92%, azimuth 270/90)
 * crosses hemispheres. Elevation inverts the same way, clamped
 * to -90..90. Returns unrounded degrees; callers round. */
function lightFromHandlePos(pos, currentAzimuth) {
  function clampUnit(v) { return Math.max(-1, Math.min(1, v)); }
  var base = Math.asin(clampUnit((pos.x - 50) / 42)) * 180 / Math.PI;
  var azimuth = Math.cos(currentAzimuth * Math.PI / 180) >= 0
    ? base : 180 - base;
  azimuth = ((azimuth % 360) + 360) % 360;
  var elevation = Math.asin(clampUnit((50 - pos.y) / 42)) *
                  180 / Math.PI;
  return { azimuth: azimuth,
           elevation: Math.max(-90, Math.min(90, elevation)) };
}
/* Pointer position as percent of a rect (any panel size/scale:
 * percentages, never pixels). */
function pointerPercent(clientX, clientY, rect) {
  return { x: rect.width ? (clientX - rect.left) / rect.width * 100 : 50,
           y: rect.height ? (clientY - rect.top) / rect.height * 100 : 50 };
}
/* Where the handle centre should go for a pointer at
 * pointerPct, given the grab offset (pointer minus handle
 * centre, both in percent, captured on pointerdown). Keeping
 * the offset means no jump on grab and the handle moves exactly
 * as far as the pointer, wherever on the handle it was grabbed. */
function dragTargetPercent(pointerPct, grabOffsetPct) {
  return { x: pointerPct.x - grabOffsetPct.x,
           y: pointerPct.y - grabOffsetPct.y };
}
function renderHandles() {
  var box = $("handles"); box.innerHTML = "";
  state.lights.forEach(function (light, i) {
    var h = document.createElement("div");
    h.className = "handle" + (light.enabled ? "" : " off");
    h.textContent = light.name.slice(0, 1).toUpperCase();
    h.title = light.name + " — drag to move";
    h.style.background = light.color;
    var pos = handlePos(light);
    h.style.left = pos.x + "%"; h.style.top = pos.y + "%";
    h.addEventListener("pointerdown", function (ev) {
      ev.preventDefault(); h.setPointerCapture(ev.pointerId);
      // Absolute 1:1 drag. The old relative drag applied
      // dAz = dx/width*360, but handle x = 50 + 42*sin(azimuth)
      // percent, so the handle moved ~2.64*cos(azimuth) times
      // the pointer -- racing away at the front, backwards for
      // back lights. Now the target handle centre is the pointer
      // percent minus the grab offset, inverted through
      // lightFromHandlePos (branch by continuity from the
      // current azimuth each move), so the handle stays under
      // the pointer at any panel size. No light change on grab:
      // no jump, wherever on the handle the pointer landed.
      var rect0 = $("stage").getBoundingClientRect();
      var grabPct = pointerPercent(ev.clientX, ev.clientY, rect0);
      var centre0 = handlePos(light);
      var grabOffset = { x: grabPct.x - centre0.x,
                         y: grabPct.y - centre0.y };
      function move(e2) {
        var r = $("stage").getBoundingClientRect();
        var target = dragTargetPercent(
          pointerPercent(e2.clientX, e2.clientY, r), grabOffset);
        var next = lightFromHandlePos(target, light.azimuth);
        light.azimuth = Math.round(next.azimuth) % 360;
        light.elevation = Math.round(next.elevation);
        var p2 = handlePos(light);
        h.style.left = p2.x + "%"; h.style.top = p2.y + "%";
        markCustom(); syncLightCard(i); refreshStage(true);
      }
      function up() {
        h.removeEventListener("pointermove", move);
        h.removeEventListener("pointerup", up);
        h.removeEventListener("pointercancel", up);
        refreshStage();
      }
      h.addEventListener("pointermove", move);
      h.addEventListener("pointerup", up);
      h.addEventListener("pointercancel", up);
    });
    box.appendChild(h);
  });
}
function sliderRow(label, min, max, step, value, oninput) {
  var row = document.createElement("div"); row.className = "sliderRow";
  row.innerHTML = "<span></span><input type='range'><output></output>";
  row.querySelector("span").textContent = label;
  var input = row.querySelector("input"), out = row.querySelector("output");
  input.min = min; input.max = max; input.step = step; input.value = value;
  out.textContent = value;
  input.addEventListener("input", function () {
    out.textContent = input.value; oninput(parseFloat(input.value)); });
  row._sync = function (v) { input.value = v; out.textContent = v; };
  return row;
}
var lightCards = [];
function renderLights() {
  var box = $("lightList"); box.innerHTML = ""; lightCards = [];
  state.lights.forEach(function (light, i) {
    var card = document.createElement("div"); card.className = "lightCard";
    var head = document.createElement("div"); head.className = "lightHead";
    head.innerHTML = '<input type="checkbox"><b></b>' +
      '<select style="width:auto"><option>point</option>' +
      '<option>spot</option><option>rim</option></select>' +
      '<input type="color"><button class="ghost del">✕</button>';
    head.querySelector("b").textContent = light.name;
    var on = head.querySelector("input[type=checkbox]");
    on.checked = light.enabled;
    on.addEventListener("change", function () {
      light.enabled = on.checked; markCustom(); refreshStage(); });
    var kind = head.querySelector("select"); kind.value = light.kind;
    kind.addEventListener("change", function () {
      light.kind = kind.value; markCustom(); refreshStage(); });
    var col = head.querySelector("input[type=color]"); col.value = light.color;
    col.addEventListener("input", function () {
      light.color = col.value; markCustom(); refreshStage(); });
    head.querySelector(".del").addEventListener("click", function () {
      if (state.lights.length <= 1) {
        status("Keep at least one light.", "err"); return; }
      state.lights.splice(i, 1); markCustom(); renderLights(); refreshStage();
    });
    card.appendChild(head);
    var rows = {};
    [["azimuth","Azimuth",0,360,1],["elevation","Elevation",-60,90,1],
     ["intensity","Intensity",0,3,0.01]].forEach(function (spec) {
      var row = sliderRow(spec[1], spec[2], spec[3], spec[4],
        light[spec[0]], function (v) { light[spec[0]] = v; markCustom(); refreshStage(); });
      rows[spec[0]] = row; card.appendChild(row);
    });
    lightCards.push(rows);
    box.appendChild(card);
  });
}
function syncLightCard(i) {
  var rows = lightCards[i]; if (!rows) return;
  rows.azimuth._sync(state.lights[i].azimuth);
  rows.elevation._sync(state.lights[i].elevation);
}
$("addLight").addEventListener("click", function () {
  // length+1 reuses a name after a delete (two "light3"s), and
  // named lights are matched by name downstream.
  var n = state.lights.length + 1;
  while (state.lights.some(function (l) { return l.name === "light" + n; }))
    n++;
  state.lights.push({ name: "light" + n, enabled: true, azimuth: 270,
    elevation: 30, intensity: 0.9, color: "#37e0ff", kind: "point",
    x: 0, y: 0, distance: 2.2, radius: 2.5, wrap: 0.35,
    cone_angle: 45, cone_softness: 0.4 });
  markCustom(); renderLights(); refreshStage();
  status("Light added — drag its handle on the preview.", "ok");
});
var lookRows = {};
LOOK.forEach(function (spec) {
  var row = sliderRow(spec[1], spec[2], spec[3],
    spec[4], look[spec[0]], function (v) {
      look[spec[0]] = v; markCustom(); refreshStage(); });
  lookRows[spec[0]] = row;
  $("lookSliders").appendChild(row);
});
function syncLookSliders() {
  LOOK.forEach(function (spec) {
    if (lookRows[spec[0]]) lookRows[spec[0]]._sync(look[spec[0]]);
  });
}
$("relStyle").addEventListener("change", function () {
  markCustom(); refreshStage(); });
function applyPresetChoice() {
  saveRemembered();
  var name = activePreset();
  status(name ? "Preset applied: " + name +
                " — preview and render use it; editing any slider " +
                "switches back to Custom."
              : "Custom settings — the sliders below drive preview " +
                "and render.", "ok");
  refreshStage();
}
$("relPreset").addEventListener("change", applyPresetChoice);
$("relPreviews").addEventListener("click", function () {
  if (!state.jobDir) { ensureJobDir(function () { $("relPreviews").click(); }); return; }
  runEngine(["-m", "amvfx", "relight", state.jobDir, "--preset-previews"],
    "Rendering preset previews on your clip", function (err) {
      if (err) return;
      var box = $("relThumbs"); box.innerHTML = "";
      PRESETS.forEach(function (name) {
        var img = document.createElement("img");
        img.src = fileUrl(state.jobDir + "/preset_previews/" + name + ".png") +
                  "?t=" + Date.now();
        img.title = name;
        img.addEventListener("click", function () {
          $("relPreset").value = name; applyPresetChoice(); });
        box.appendChild(img);
      });
      status("Preset previews on your clip — click one to apply.", "ok");
    });
});
$("relRender").addEventListener("click", function () {
  if (!state.jobDir) { ensureJobDir(function () { $("relRender").click(); }); return; }
  // Snapshot job + settings at click time: the completion handler
  // re-read state.jobDir/relightSettings(), so switching job or
  // dragging a light during the render imported the wrong folder
  // with controls that did not match the rendered frames.
  var jobDir = state.jobDir;
  var preset = activePreset();
  var settings = relightSettings();
  // Snapshot the pending comp layer too: if this render came
  // from "Relight selected layer", the import lands directly
  // above that layer in its comp, at its timing.
  var pending = pendingRelightLayer;
  var args = ["-m", "amvfx", "relight", jobDir];
  if (preset) {
    // --preset alone: with --settings too, the CLI discards the
    // preset (settings win) while the record still claims it.
    args = args.concat(["--preset", preset]);
  } else {
    var settingsPath = jobDir + "/cep_relight_settings.json";
    try {
      node.fs.writeFileSync(settingsPath,
        JSON.stringify(settings, null, 2));
    } catch (e) {
      status("Could not write settings: " + e.message, "err"); return; }
    args = args.concat(["--settings", settingsPath]);
  }
  runEngine(args,
    preset ? "Rendering relight preset " + preset + " (all passes)"
           : "Rendering relight (all passes)", function (err) {
      if (err) return;
      if (state.jobDir === jobDir) setJobDir(jobDir);
      refreshRevertButton();
      // Controls null must describe the render that just happened:
      // the engine's own relight_settings.json, not stale sliders
      // (for a preset the sliders never held the look at all).
      try {
        var rec = JSON.parse(node.fs.readFileSync(
          jobDir + "/relight_settings.json", "utf8"));
        if (rec && rec.settings) settings = rec.settings;
      } catch (e2) {}
      var importArg = { jobDir: jobDir, settings: settings };
      if (pending) {
        importArg.aboveLayerIndex = pending.index;
        importArg.aboveLayerName = pending.name;
        importArg.compName = pending.compName;
        if (pending.inPoint !== null &&
            pending.inPoint !== undefined)
          importArg.inPoint = pending.inPoint;
        if (pending.outPoint !== null &&
            pending.outPoint !== undefined)
          importArg.outPoint = pending.outPoint;
        if (pending.startTime !== null &&
            pending.startTime !== undefined)
          importArg.startTime = pending.startTime;
      }
      host("amvfxImportRelitJson", importArg,
           function (res) {
             var name = hostResult(res); if (name === null) return;
             if (pending && pendingRelightLayer === pending) {
               pendingRelightLayer = null;
               updateRelightLayerNote();
             }
             status("Relit frames imported into comp “" + name +
                    "”" + (pending
                      ? " above layer “" + pending.name +
                        "” at its timing"
                      : "") +
                    " (controls null is record only \u2014 " +
                    "re-render to change the look).", "ok");
           });
    });
});
/* Relight revert snapshots (research #11): the engine snapshots
 * the previous relit output + relight_settings.json into
 * <job>/relight_snapshots/v<N>/ before a re-render overwrites
 * them. The button is enabled only when a snapshot exists for
 * the loaded job; revert runs the engine helper, which snapshots
 * the current look first (revert again = redo). */
function relightSnapshotVersions(jobDir) {
  if (!node || !jobDir) return [];
  try {
    return node.fs.readdirSync(jobDir + "/relight_snapshots")
      .map(function (n) {
        var m = /^v(\d+)$/.exec(n); return m ? +m[1] : 0; })
      .filter(function (v) { return v > 0; })
      .sort(function (a, b) { return a - b; });
  } catch (e) { return []; }
}
function refreshRevertButton() {
  var btn = $("relRevert"); if (!btn) return;
  var versions = relightSnapshotVersions(state.jobDir);
  btn.disabled = !versions.length;
  btn.textContent = versions.length
    ? "Revert to previous relight (snapshot v" +
      versions[versions.length - 1] + ")"
    : "Revert to previous relight";
}
$("relRevert").addEventListener("click", function () {
  if (!state.jobDir) {
    ensureJobDir(function () { $("relRevert").click(); }); return; }
  var jobDir = state.jobDir;
  if (!relightSnapshotVersions(jobDir).length) {
    refreshRevertButton();
    status("No relight snapshot for this job yet — one is taken " +
           "automatically before a re-render overwrites the " +
           "previous relit output.", "err"); return; }
  runEngine(["-m", "amvfx", "relight", jobDir, "--revert"],
    "Reverting to the previous relight", function (err, tail) {
      if (err) return;
      var record = null;
      try {
        var text = String(tail || "");
        record = JSON.parse(text.slice(text.indexOf("{"),
                                       text.lastIndexOf("}") + 1));
      } catch (e) { record = null; }
      if (state.jobDir === jobDir) setJobDir(jobDir);
      refreshRevertButton(); refreshStage();
      var settings = relightSettings();
      try {
        var rec = JSON.parse(node.fs.readFileSync(
          jobDir + "/relight_settings.json", "utf8"));
        if (rec && rec.settings) settings = rec.settings;
      } catch (e2) {}
      host("amvfxImportRelitJson",
           { jobDir: jobDir, settings: settings },
           function (res) {
             var name = hostResult(res); if (name === null) return;
             status("Reverted to relight snapshot v" +
                    (record && record.reverted_to_version
                      ? record.reverted_to_version : "?") +
                    " and imported into comp “" + name +
                    "”. The look you replaced was snapshotted " +
                    "first — Revert again to redo it.", "ok");
           });
    }, { maxTail: 16384 });
});
$("relBuild").addEventListener("click", function () {
  if (activePreset())
    status("Building the comp with the Custom slider values — " +
           "preset “" + activePreset() + "” applies to preview/" +
           "render; render it to import the preset look.");
  importJob(state.jobDir || $("jobDir").value.trim() ||
            localStorage.getItem("amvfxJobDir") || "", true); });

/* ---------- relight rig: AE comp lights <-> panel ---------- */
function applyCompLights(result) {
  var settings = result.settings || {};
  var notes = (result.notes || []).slice();
  var raw = Array.isArray(settings.lights) ? settings.lights : [];
  raw.forEach(function (l) {
    if (l && typeof l.intensity === "number" && l.intensity > 3)
      notes.push(l.name + " intensity " + l.intensity +
                 " clamped to the panel slider max 3");
    if (l && typeof l.elevation === "number" && l.elevation < -60)
      notes.push(l.name + " elevation " +
                 Math.round(l.elevation) +
                 " clamped to the panel slider min -60");
  });
  if (raw.length) state.lights = sanitizeLights(raw);
  if (typeof settings.ambient_intensity === "number")
    look.ambient_intensity =
      clampNum(settings.ambient_intensity, 0, 1, look.ambient_intensity);
  if (/^#[0-9a-f]{6}$/i.test(settings.ambient_color || "")) {
    state.ambientColor = settings.ambient_color.toLowerCase();
    if ($("ambientColor")) $("ambientColor").value = state.ambientColor;
  }
  if ($("relPreset").value) $("relPreset").value = "";
  renderLights(); syncLookSliders(); saveRemembered(); refreshStage();
  status("Read " + result.count + " light(s) from comp \u201c" +
         result.comp + "\u201d into Relight Studio (Custom). " +
         "Preview/render now use them." +
         (notes.length ? " Notes: " + notes.join("; ") + "." : ""),
         "ok");
}
function rigAction(action) {
  if (state.importBusy) {
    status("An import is already running \u2014 wait for it to " +
           "finish before reading/building the light rig.", "err");
    return;
  }
  setImportBusy(true);
  function done() { setImportBusy(false); }
  if (action === "read") {
    status("Reading light layers from the active comp\u2026");
    host("amvfxReadCompLightsJson",
         { settings: relightSettings() }, function (res) {
      done();
      var payload = hostResult(res); if (payload === null) return;
      var result;
      try { result = JSON.parse(payload); }
      catch (e) {
        status("Read comp lights reply unreadable: " + payload,
               "err"); return;
      }
      applyCompLights(result);
    });
  } else {
    if (activePreset())
      status("Building the rig from the Custom slider values \u2014 " +
             "preset \u201c" + activePreset() + "\u201d applies to " +
             "preview/render; render it to import the preset look.");
    else status("Building AE light rig in the active comp\u2026");
    host("amvfxBuildRelightRigJson",
         { settings: relightSettings() }, function (res) {
      done();
      var msg = hostResult(res); if (msg === null) return;
      status(msg, "ok");
    });
  }
}
$("readCompLights").addEventListener("click", function () {
  rigAction("read"); });
$("buildRig").addEventListener("click", function () {
  rigAction("build"); });
$("ambientColor").addEventListener("input", function () {
  state.ambientColor = $("ambientColor").value;
  markCustom(); refreshStage();
});

/* ---------- third-party plugins (WIP) ---------- */
function renderPluginReport(report, detectedAt, stale) {
  var box = $("pluginResults"); box.innerHTML = "";
  if (!report || !report.plugins ||
      typeof report.plugins !== "object") return;
  /* A re-rendered saved report must not read as a fresh
   * detection: it carries when it was detected, and a report
   * restored from a previous session is labelled stale (plugins
   * may have been installed/removed since). */
  var when = detectedAt && !isNaN(Date.parse(detectedAt))
    ? new Date(detectedAt).toLocaleString() : "";
  var meta = document.createElement("div");
  meta.className = "hint pluginReportMeta";
  meta.textContent = stale
    ? "Saved plugin detection" + (when ? " from " + when : "") +
      " — may be stale if plugins changed since; re-run " +
      "“Detect plugins” to refresh."
    : "Detected " + (when || "just now") + ".";
  box.appendChild(meta);
  Object.keys(report.plugins).forEach(function (pid) {
    var pl = report.plugins[pid], row = document.createElement("div");
    row.textContent = (pl.detected ? "✓ " : "— ") + pl.name +
      " (" + pl.vendor + ")" +
      (pl.detected ? "" : " — not detected");
    box.appendChild(row);
  });
  Object.keys(report.presets || {}).forEach(function (presetId) {
    var pr = report.presets[presetId], row = document.createElement("div");
    var label = document.createElement("span");
    label.textContent = pr.available
      ? pr.name + " — unlocked" + ((pr.steps && pr.steps.length > 1)
          ? " (stack: " + pr.steps.map(function (s) {
              return s.display_name; }).join(" + ") + ")" : "")
      : pr.name + " — locked. " + pr.needs_message;
    row.appendChild(label);
    if (pr.available && pr.apply && pr.apply.match_name) {
      // The engine picks the effect that fits this preset (a suite's
      // first reported effect may be the wrong tool entirely).
      var via = { name: pr.apply.plugin_name };
      var eff = { matchName: pr.apply.match_name };
      if (eff.matchName) {
        var btn = document.createElement("button");
        btn.className = "ghost slim"; btn.textContent = "Apply to selected layer";
        btn.addEventListener("click", function () {
          host("amvfxApplyEffectJson",
               { matchName: eff.matchName, pluginName: via.name,
                 presetName: pr.name,
                 steps: (pr.steps || []).map(function (s) {
                   return { matchName: s.match_name,
                            pluginName: s.plugin_name,
                            displayName: s.display_name }; }) },
               function (res) {
                 var msg = hostResult(res); if (msg === null) return;
                 status(msg, "ok");
               });
        });
        row.appendChild(btn);
      }
    }
    box.appendChild(row);
  });
}
$("detectPlugins").addEventListener("click", function () {
  if (!node) { status("Node unavailable in panel — cannot run detection.", "err"); return; }
  host("amvfxProbeEffectsJson", {}, function (res) {
    var payload = hostResult(res); if (payload === null) return;
    var effects;
    try { effects = JSON.parse(payload); }
    catch (e) { status("Plugin probe returned unreadable data: " +
                        e.message, "err"); return; }
    var tmp = node.os.tmpdir();
    var effectsPath = tmp + "/amvfx_ae_effects.json";
    var reportPath = tmp + "/amvfx_ae_plugins.json";
    try { node.fs.writeFileSync(effectsPath, JSON.stringify(effects)); }
    catch (e2) { status("Could not write probe file: " + e2.message, "err"); return; }
    runEngine(["-m", "amvfx", "plugins", effectsPath, "--out", reportPath],
      "Detecting After Effects plugins", function (err) {
        if (err) return;
        var report;
        try { report = JSON.parse(node.fs.readFileSync(reportPath, "utf8")); }
        catch (e3) { status("Plugin report unreadable: " + e3.message, "err"); return; }
        var detectedAt = new Date().toISOString();
        try { localStorage.setItem("amvfxPluginReport",
              JSON.stringify({ detected_at: detectedAt,
                               report: report })); } catch (e4) {}
        renderPluginReport(report, detectedAt, false);
        var n = (report.summary && report.summary.detected || []).length;
        status("Plugin detection done — " + n + " plugin(s) detected, " +
               (report.summary.presets_available || []).length +
               " extra preset(s) unlocked.", "ok");
      });
  });
});
try {
  var savedReport = JSON.parse(
    localStorage.getItem("amvfxPluginReport") || "null");
  if (savedReport && savedReport.report)
    renderPluginReport(savedReport.report,
                       savedReport.detected_at, true);
  else if (savedReport)
    // Pre-timestamp stored report: age unknown, definitely stale.
    renderPluginReport(savedReport, "", true);
} catch (e) {}

/* ---------- character stage (WIP) ---------- */
[["pickStageChar", "stageChar"], ["pickStagePlate", "stagePlate"]]
  .forEach(function (pair) {
    $(pair[0]).addEventListener("click", function () {
      pick("file", pair[1], function (p) {
        try { localStorage.setItem("amvfx_" + pair[1], p); } catch (e) {}
      });
    });
    try { $(pair[1]).value =
            localStorage.getItem("amvfx_" + pair[1]) || ""; } catch (e) {}
  });
[["stageScale", "stageScaleVal"], ["stageCenter", "stageCenterVal"],
 ["stageBottom", "stageBottomVal"], ["stageShadow", "stageShadowVal"],
 ["stageSoft", "stageSoftVal"], ["stageRim", "stageRimVal"]]
 .forEach(function (pair) {
  $(pair[0]).addEventListener("input", function () {
    $(pair[1]).textContent = $(pair[0]).value; });
});
$("stageRun").addEventListener("click", function () {
  var charPath = expandHome($("stageChar").value.trim());
  var platePath = expandHome($("stagePlate").value.trim());
  if (!charPath || !platePath) {
    status("Pick a character cut-out and a background plate first.", "err");
    return;
  }
  if (!exists(charPath)) {
    status("Character file not found: " + charPath, "err"); return; }
  if (!exists(platePath)) {
    status("Plate file not found: " + platePath, "err"); return; }
  var outDir = state.jobDir || node.path.dirname(platePath);
  var out = outDir + "/amvfx_staged.png";
  var args = ["-m", "amvfx", "stage", charPath, platePath, "-o", out,
    "--scale", String(+$("stageScale").value / 100),
    "--center-x", String(+$("stageCenter").value / 100),
    "--bottom-y", String(+$("stageBottom").value / 100),
    "--shadow-opacity", String(+$("stageShadow").value / 100),
    "--shadow-softness", String(+$("stageSoft").value),
    "--rim-strength", String(+$("stageRim").value / 100)];
  if ($("stageLook").value) args.push("--look", $("stageLook").value);
  runEngine(args, "Staging character on plate", function (err) {
    if (err) return;
    var box = $("stagePreview");
    box.classList.remove("hidden");
    box.innerHTML = '<img src="' + fileUrl(out) + "?t=" + Date.now() + '">';
    host("amvfxImportStagedJson", { path: out }, function (res) {
      var msg = hostResult(res); if (msg === null) return;
      status(msg, "ok");
    });
  });
});

/* ---------- comp layer sync (Stage / Relight) ----------
 * The active AE comp's layers, read from the host
 * (amvfxCompLayersJson) and polled every 3s while the Stage or
 * Relight tab is open and the panel is visible. Selections are
 * preserved by index+name across polls; untouched roles default
 * from the AE selection (first selected visual layer =
 * character/relight target, second = plate). */
var compSelTouched = { character: false, plate: false,
                       light: false, relight: false };
function compLayerKind(layer) {
  return String(layer.kind || layer.type || "layer").toLowerCase();
}
function compLayerNum(v) {
  return (typeof v === "number" && isFinite(v)) ? v : null;
}
function normalizeCompLayers(info) {
  var layers = [];
  (Array.isArray(info.layers) ? info.layers : [])
    .forEach(function (l, i) {
      if (!l || typeof l !== "object") return;
      var index = (typeof l.index === "number") ? l.index : i + 1;
      layers.push({
        index: index,
        name: String(l.name || ("Layer " + index)),
        kind: compLayerKind(l),
        selected: !!l.selected,
        enabled: l.enabled !== false,
        is3d: !!(l.is3d || l.is3D || l.threeD),
        hasMask: !!(l.hasMask || l.mask || l.masks),
        hasRotoBrush: !!(l.hasRotoBrush || l.rotobrush ||
                         l.rotoBrush),
        inPoint: compLayerNum(l.inPoint),
        outPoint: compLayerNum(l.outPoint),
        startTime: compLayerNum(l.startTime)
      });
    });
  var selected = [];
  (Array.isArray(info.selectedLayers) ? info.selectedLayers : [])
    .forEach(function (s) {
      var idx = (typeof s === "number") ? s
        : (s && typeof s.index === "number" ? s.index : null);
      if (idx !== null && selected.indexOf(idx) < 0)
        selected.push(idx);
    });
  layers.forEach(function (l) {
    if (selected.indexOf(l.index) >= 0) l.selected = true;
  });
  if (!selected.length)
    layers.forEach(function (l) {
      if (l.selected) selected.push(l.index); });
  compState = {
    compName: String(info.compName || info.comp || info.name || ""),
    layers: layers, selectedLayers: selected, error: "" };
}
function compLayerByIndex(index) {
  for (var i = 0; i < compState.layers.length; i++)
    if (compState.layers[i].index === index)
      return compState.layers[i];
  return null;
}
/* Re-find a preserved pick: exact index+name first, then a
 * unique layer with that name (layers inserted above shift
 * indices; the name is the identity the user picked). */
function findCompLayer(pick) {
  if (!pick) return null;
  var byIndex = compLayerByIndex(pick.index);
  if (byIndex && byIndex.name === pick.name) return byIndex;
  var matches = compState.layers.filter(function (l) {
    return l.name === pick.name; });
  return matches.length === 1 ? matches[0] : null;
}
function isVisualLayer(l) {
  var k = compLayerKind(l);
  return k !== "light" && k !== "camera";
}
function resolveCompSelections() {
  var selectedVisual = compState.selectedLayers
    .map(compLayerByIndex)
    .filter(function (l) { return l && isVisualLayer(l); });
  var firstLight = null;
  compState.layers.forEach(function (l) {
    if (!firstLight && compLayerKind(l) === "light")
      firstLight = l; });
  var defaults = { character: selectedVisual[0] || null,
                   plate: selectedVisual[1] || null,
                   light: firstLight,
                   relight: selectedVisual[0] || null };
  var filters = { character: isVisualLayer, plate: isVisualLayer,
                  relight: isVisualLayer,
                  light: function (l) {
                    return compLayerKind(l) === "light"; } };
  ["character", "plate", "light", "relight"].forEach(function (role) {
    var kept = findCompLayer(compSel[role]);
    if (kept && !filters[role](kept)) kept = null;
    // An explicit "(none)" plate pick stays none across polls;
    // every other missing pick falls back to the AE-selection
    // default.
    var chosen = kept || (compSelTouched[role] &&
                          compSel[role] === null && role === "plate"
                          ? null : defaults[role]);
    compSel[role] = chosen
      ? { index: chosen.index, name: chosen.name } : null;
  });
}
function fillLayerSelect(id, layers, pick, noneLabel) {
  var sel = $(id); if (!sel) return;
  sel.innerHTML = "";
  if (noneLabel) {
    var none = document.createElement("option");
    none.value = ""; none.textContent = noneLabel;
    sel.appendChild(none);
  }
  layers.forEach(function (l) {
    var opt = document.createElement("option");
    opt.value = String(l.index);
    opt.textContent = l.index + ". " + l.name + " [" + l.kind + "]" +
      (l.selected ? " · selected" : "") +
      (l.enabled ? "" : " · off");
    sel.appendChild(opt);
  });
  sel.value = pick ? String(pick.index) : "";
}
function updateRelightLayerNote() {
  var note = $("relCompNote"); if (!note) return;
  if (pendingRelightLayer) {
    note.textContent = "Pending: after passes generate, press " +
      "Render relight + import to AE — relit frames import " +
      "above “" + pendingRelightLayer.name + "” in comp “" +
      pendingRelightLayer.compName + "” at its timing.";
  } else if (compState.error) {
    note.textContent = compState.error;
  } else if (compState.layers.length) {
    note.textContent = "Comp “" + compState.compName + "”: " +
      compState.layers.length + " layer(s), " +
      compState.selectedLayers.length + " selected in AE. " +
      "Defaults to the first selected layer.";
  } else {
    note.textContent = "No comp layers read yet — open a comp " +
      "in After Effects.";
  }
}
function clearPendingRelightLayer() {
  if (!pendingRelightLayer) return;
  pendingRelightLayer = null;
  updateRelightLayerNote();
}
function renderCompLayers() {
  var visual = compState.layers.filter(isVisualLayer);
  var lights = compState.layers.filter(function (l) {
    return compLayerKind(l) === "light"; });
  var head = $("stageCompName");
  if (head) head.textContent = compState.error
    ? compState.error
    : compState.compName
      ? "Comp “" + compState.compName + "” — " +
        compState.layers.length + " layer(s), " +
        compState.selectedLayers.length + " selected in AE."
      : "No comp read yet — open a comp in After Effects.";
  var box = $("stageCompLayers");
  if (box) {
    box.innerHTML = "";
    if (!compState.layers.length) {
      var empty = document.createElement("p");
      empty.className = "hint emptyState";
      empty.textContent = compState.error ||
        "No layers in the active comp yet.";
      box.appendChild(empty);
    }
    compState.layers.forEach(function (l) {
      var row = document.createElement("div");
      row.className = "compLayerRow" +
        (l.selected ? " selected" : "") +
        (l.enabled ? "" : " off");
      var idx = document.createElement("span");
      idx.className = "layerIndex";
      idx.textContent = String(l.index);
      var name = document.createElement("span");
      name.className = "layerName"; name.textContent = l.name;
      name.title = l.name;
      row.appendChild(idx); row.appendChild(name);
      function badge(text, cls) {
        var b = document.createElement("span");
        b.className = "layerBadge" + (cls ? " " + cls : "");
        b.textContent = text; row.appendChild(b);
      }
      badge(l.kind, "kind");
      if (l.hasMask) badge("mask", "on");
      if (l.hasRotoBrush) badge("rotobrush", "on");
      if (l.is3d) badge("3D");
      if (l.selected) badge("selected", "on");
      if (!l.enabled) badge("off");
      box.appendChild(row);
    });
  }
  fillLayerSelect("stageCharLayer", visual, compSel.character,
                  visual.length ? null : "(no visual layers)");
  fillLayerSelect("stagePlateLayer", visual, compSel.plate,
                  "(none — no plate)");
  fillLayerSelect("stageLightLayer", lights, compSel.light,
                  lights.length ? null : "(no AE light layers)");
  fillLayerSelect("relCompLayer", visual, compSel.relight,
                  visual.length ? null : "(no visual layers)");
  var lightSel = $("stageLightLayer");
  if (lightSel)
    lightSel.disabled = $("stageLightSource").value !== "ae" ||
                        !lights.length;
  updateRelightLayerNote();
}
function refreshCompLayers(quiet) {
  if (compPollBusy) {
    if (!quiet) status("Already reading comp layers…");
    return;
  }
  compPollBusy = true;
  host("amvfxCompLayersJson", {}, function (res) {
    compPollBusy = false;
    if (!res || res.indexOf("ERROR:") === 0) {
      var msg = res ? res.replace(/^ERROR:/, "")
        : "ExtendScript host did not respond " +
          "(amvfxCompLayersJson).";
      compState = { compName: "", layers: [],
                    selectedLayers: [], error: msg };
      // Quiet polls must not spam the status line every 3s;
      // the comp headings carry the message instead.
      if (compLayersSig !== "err:" + msg) {
        compLayersSig = "err:" + msg;
        renderCompLayers();
      }
      if (!quiet) status(msg, "err");
      return;
    }
    var raw = res.indexOf("OK:") === 0 ? res.slice(3) : res;
    var info;
    try { info = JSON.parse(raw); }
    catch (e) {
      if (!quiet)
        status("Comp layers reply unreadable: " + raw, "err");
      return;
    }
    normalizeCompLayers(info);
    resolveCompSelections();
    // Skip the DOM rebuild when nothing rendered changed: a 3s
    // poll rebuilding the list would lose scroll and flicker.
    var sig = JSON.stringify([compState.compName, compState.layers,
                              compState.selectedLayers, compSel]);
    if (sig !== compLayersSig) {
      compLayersSig = sig;
      renderCompLayers();
    }
    if (!quiet)
      status("Comp “" + compState.compName + "”: " +
             compState.layers.length + " layer(s), " +
             compState.selectedLayers.length +
             " selected in AE.", "ok");
  });
}
setInterval(function () {
  if (document.hidden ||
      (document.visibilityState &&
       document.visibilityState !== "visible")) return;
  if (activeTab !== "studio" && activeTab !== "stage") return;
  refreshCompLayers(true);
}, 3000);
function pickFromLayerSelect(id) {
  var sel = $(id);
  if (!sel || sel.value === "") return null;
  var layer = compLayerByIndex(parseInt(sel.value, 10));
  return layer ? { index: layer.index, name: layer.name } : null;
}
[["stageCharLayer", "character"], ["stagePlateLayer", "plate"],
 ["stageLightLayer", "light"], ["relCompLayer", "relight"]]
 .forEach(function (pair) {
  $(pair[0]).addEventListener("change", function () {
    compSel[pair[1]] = pickFromLayerSelect(pair[0]);
    compSelTouched[pair[1]] = true;
  });
});
$("stageLightSource").addEventListener("change", function () {
  var lights = compState.layers.filter(function (l) {
    return compLayerKind(l) === "light"; });
  $("stageLightLayer").disabled =
    $("stageLightSource").value !== "ae" || !lights.length;
});
$("stageCompRefresh").addEventListener("click", function () {
  refreshCompLayers(false); });
$("relCompRefresh").addEventListener("click", function () {
  refreshCompLayers(false); });
renderCompLayers();

/* Rig key for stage shadows: the enabled light named "key",
 * else the first enabled light, else the first light. */
function rigKeyLight() {
  var key = null, firstEnabled = null;
  state.lights.forEach(function (l) {
    if (!l.enabled) return;
    if (!firstEnabled) firstEnabled = l;
    if (!key && String(l.name).toLowerCase() === "key") key = l;
  });
  var l = key || firstEnabled || state.lights[0];
  return l ? { azimuth: l.azimuth, elevation: l.elevation,
               name: l.name } : null;
}
var stageShadowBusy = false;
$("stageCreateShadow").addEventListener("click", function () {
  if (stageShadowBusy) {
    status("Already creating a shadow layer…"); return; }
  var character = compLayerByIndex(
    (pickFromLayerSelect("stageCharLayer") || {}).index);
  if (!character) {
    status("Pick a character layer first — open a comp in " +
           "After Effects and Refresh layers.", "err");
    return;
  }
  var platePick = pickFromLayerSelect("stagePlateLayer");
  var plate = platePick ? compLayerByIndex(platePick.index) : null;
  if (plate && plate.index === character.index) {
    status("Character and plate are the same layer — pick a " +
           "different background plate (or none).", "err");
    return;
  }
  var lightSource = $("stageLightSource").value === "ae"
    ? "ae" : "rig";
  var lightPick = pickFromLayerSelect("stageLightLayer");
  var lightLayer = lightPick
    ? compLayerByIndex(lightPick.index) : null;
  if (lightSource === "ae" && !lightLayer) {
    status("Pick an AE 3D light layer, or switch the shadow " +
           "light source to the Relight rig key light.", "err");
    return;
  }
  var payload = {
    compName: compState.compName,
    characterIndex: character.index,
    characterName: character.name,
    plateIndex: plate ? plate.index : null,
    plateName: plate ? plate.name : null,
    lightSource: lightSource,
    lightIndex: lightSource === "ae" ? lightLayer.index : null,
    lightName: lightSource === "ae" ? lightLayer.name : null,
    rig: rigKeyLight(),
    opacity: +$("stageShadow").value / 100,
    softness: +$("stageSoft").value
  };
  stageShadowBusy = true;
  $("stageCreateShadow").disabled = true;
  status("Creating shadow layer for “" + character.name + "”…");
  host("amvfxCreateStageShadowJson", payload, function (res) {
    stageShadowBusy = false;
    $("stageCreateShadow").disabled = false;
    var msg = hostResult(res); if (msg === null) return;
    status(msg, "ok");
    refreshCompLayers(true);
  });
});

/* Relight a comp layer: resolve its source through the host
 * (same reply shape as the selected-clip button), set it as the
 * Generate source, remember the layer so the relight render
 * imports back above it, and start the existing generate flow. */
var relCompBusy = false;
$("relCompRelight").addEventListener("click", function () {
  if (relCompBusy) {
    status("Already resolving that layer…"); return; }
  var pick = pickFromLayerSelect("relCompLayer");
  var layer = pick ? compLayerByIndex(pick.index) : null;
  if (!layer) {
    status("Pick a comp layer first — open a comp in After " +
           "Effects and Refresh layers.", "err");
    return;
  }
  relCompBusy = true;
  $("relCompRelight").disabled = true;
  status("Resolving layer “" + layer.name + "” source…");
  host("amvfxSelectedLayerSourceJson",
       { index: layer.index, compName: compState.compName,
         name: layer.name },
       function (res) {
    relCompBusy = false;
    $("relCompRelight").disabled = false;
    var raw = hostResult(res); if (raw === null) return;
    var info;
    try { info = JSON.parse(raw); }
    catch (e) {
      status("Layer source reply unreadable: " + raw, "err");
      return;
    }
    if (!info.path) {
      status("Layer “" + layer.name + "” has no resolvable " +
             "source file" +
             (info.note ? ": " + info.note : "."), "err");
      return;
    }
    $("src").value = info.path;
    state.selStart = (typeof info.start === "number")
      ? info.start : -1;
    state.selEnd = (typeof info.end === "number") ? info.end : -1;
    previewSource(info.path); saveRemembered();
    function firstNum(a, b) {
      return (typeof a === "number") ? a
        : (typeof b === "number" ? b : null); }
    pendingRelightLayer = {
      compName: compState.compName,
      index: layer.index,
      name: info.layerName || layer.name,
      kind: info.kind || layer.kind,
      inPoint: firstNum(info.inPoint, layer.inPoint),
      outPoint: firstNum(info.outPoint, layer.outPoint),
      startTime: firstNum(info.startTime, layer.startTime)
    };
    updateRelightLayerNote();
    status("Source set from layer “" + pendingRelightLayer.name +
           "”" + (info.note ? " " + info.note : "") +
           " Generating passes — then press Render relight + " +
           "import to AE and the relit frames land above that " +
           "layer at its timing.", "ok");
    $("gen").click();
  });
});

/* ---------- customize ---------- */
var ACCENTS = [["#ff4d8d","#37e0ff"],["#37e0ff","#b6ff4d"],
               ["#ffb84d","#ff4d8d"],["#9d6bff","#37e0ff"],
               ["#3ddc97","#37e0ff"],["#f2f2fa","#9a9a9a"]];
// Theme accent pairs, matching client/styles.css body[data-theme]
// (midnight = the :root pair). Desktop theme buttons reset the
// accent to the theme pair; the CEP theme select did not, so an
// accent picked once overrode every later theme forever and there
// was no way back to a theme's own colours.
var THEME_ACCENTS = {
  midnight: ["#ff4d8d", "#37e0ff"], sakura: ["#ff8fb8", "#ffd1e3"],
  neon: ["#37e0ff", "#b6ff4d"], mono: ["#f2f2fa", "#9a9a9a"],
  sunset: ["#ff7b00", "#ff2e63"], forest: ["#2ee66b", "#08d9d6"]};
var reducedMotionQuery = window.matchMedia
  ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
function motionOff(c) {
  // The OS reduced-motion preference counts too (desktop honours it
  // via its Motion setting; the panel only had its own checkbox).
  return c.animations === false ||
    !!(reducedMotionQuery && reducedMotionQuery.matches);
}
/* Match-host colours from CEP appSkinInfo (Adobe CEP cookbook:
   panelBackgroundColorSRGB is the sRGB panel colour; RGBColor
   channels are 0-255 per the bundled CSInterface). Pure +
   node-tested. Panels step away from the host colour (lighter on
   a dark AE, darker on a light AE) and ink/muted flip with it,
   so text stays readable at either AE brightness. Accents are
   deliberately untouched: they are the user's AMVFX identity. */
function hostSkinColors(skin) {
  var src = skin && (skin.panelBackgroundColorSRGB ||
                     skin.panelBackgroundColor);
  var c = src && src.color;
  if (!c) return null;
  var rgb = [c.red, c.green, c.blue].map(function (v) {
    v = Number(v);
    return isFinite(v) ? Math.min(255, Math.max(0, Math.round(v)))
                       : null; });
  if (rgb.indexOf(null) >= 0) return null;
  var lum = (0.2126 * rgb[0] + 0.7152 * rgb[1] +
             0.0722 * rgb[2]) / 255;
  var light = lum > 0.5;
  function shade(t) {  // t>0 steps panel-ward from the host colour
    var target = light ? 0 : 255;
    return "#" + rgb.map(function (v) {
      return Math.round(v + (target - v) * t)
        .toString(16).padStart(2, "0"); }).join("");
  }
  return { "--bg": shade(0), "--panel": shade(0.06),
           "--panel2": shade(0.12), "--line": shade(0.22),
           "--ink": light ? "#17171f" : "#f2f2fa",
           "--muted": light ? "#4c4c5e" : "#9a9ab5" };
}
function hostSkin() {
  try {
    return cs.getHostEnvironment().appSkinInfo || null;
  } catch (e) { return null; }
}
var HOST_VARS = ["--bg", "--panel", "--panel2", "--line",
                 "--ink", "--muted"];
function applyHostSkin(c) {
  var colors = c.matchHost !== false ? hostSkinColors(hostSkin()) : null;  // default ON (Phase 4); explicit false is the opt-out
  HOST_VARS.forEach(function (name) {
    if (colors) document.body.style.setProperty(name, colors[name]);
    else document.body.style.removeProperty(name);
  });
  // Native controls/scrollbars follow the host brightness too.
  document.documentElement.style.colorScheme =
    colors && colors["--ink"] === "#17171f" ? "light" : "dark";
}
var appliedBgPath = null; // last bg value WE wrote into the field
function applyCustomize(c) {
  document.body.dataset.theme = c.theme || "midnight";
  document.body.dataset.density = c.density || "cozy";
  document.body.classList.toggle("no-anim", motionOff(c));
  applyHostSkin(c);
  if (c.accent) {
    // On <body>, not <html>: body[data-theme=...] declares --accent
    // on body, which beats a value inherited from documentElement,
    // so accent swatches did nothing outside the midnight theme.
    document.body.style.setProperty("--accent", c.accent[0]);
    document.body.style.setProperty("--accent2", c.accent[1]);
  } else {
    // No stored accent: drop any inline pair so the theme's own
    // --accent/--accent2 apply (a cleared accent used to linger
    // inline until the panel restarted).
    document.body.style.removeProperty("--accent");
    document.body.style.removeProperty("--accent2");
  }
  // Background video is motion too: animations-off must pause it
  // (it used to autoplay/loop regardless), re-enabling resumes.
  // Animated-image backgrounds (GIF/WebP) cannot be paused either:
  // hide them while motion is off instead of animating anyway.
  var bgImg = document.querySelector("#bgMedia img");
  if (bgImg) {
    var bgAnimated = /\.(gif|webp|avif)(\?|$)/i.test(
      $("bgPath").value || "");
    bgImg.style.display = (bgAnimated && motionOff(c)) ? "none" : "";
  }
  var bgVideo = document.querySelector("#bgMedia video");
  if (bgVideo) {
    if (motionOff(c)) bgVideo.pause();
    else if (bgVideo.paused) {
      var playPromise = bgVideo.play();
      if (playPromise && playPromise.catch) playPromise.catch(function () {});
    }
  }
  $("theme").value = c.theme || "midnight";
  $("density").value = c.density || "cozy";
  $("animations").checked = c.animations !== false;
  $("matchHost").checked = c.matchHost !== false;
  // Do not clobber a bg path the user typed but has not applied yet
  // when an unrelated customize control saves.
  if (appliedBgPath === null || $("bgPath").value === appliedBgPath) {
    $("bgPath").value = c.bg || "";
    appliedBgPath = c.bg || "";
  }
  setBackground(c.bg || "", true);
  Array.prototype.forEach.call(document.querySelectorAll(".swatch"),
    function (s, i) {
      var on = !!c.accent && ACCENTS[i][0] === c.accent[0] &&
        ACCENTS[i][1] === c.accent[1];
      s.classList.toggle("on", on);
      s.setAttribute("aria-pressed", String(on)); });
}
/* Stored customization is untrusted input (hand-edited, or written
   by a newer/older panel): an unknown theme/density left the
   <select> blank, a string accent made c.accent[0] its first
   character, and a non-string bg crashed the path handling.
   Keep only known-good values; anything else falls back to the
   defaults applyCustomize already uses. */
function sanitizeCustomize(c) {
  var out = {};
  if (!c || typeof c !== "object") return out;
  var themes = ["midnight", "sakura", "neon", "mono", "sunset",
                "forest"];
  if (themes.indexOf(c.theme) >= 0) out.theme = c.theme;
  if (c.density === "cozy" || c.density === "compact")
    out.density = c.density;
  if (typeof c.animations === "boolean")
    out.animations = c.animations;
  if (typeof c.matchHost === "boolean") out.matchHost = c.matchHost;
  if (typeof c.bg === "string") out.bg = c.bg;
  if (Array.isArray(c.accent) && c.accent.length === 2 &&
      /^#[0-9a-f]{6}$/i.test(c.accent[0]) &&
      /^#[0-9a-f]{6}$/i.test(c.accent[1]))
    out.accent = [c.accent[0].toLowerCase(),
                  c.accent[1].toLowerCase()];
  return out;
}
function loadCustomize() {
  try {
    return sanitizeCustomize(
      JSON.parse(localStorage.getItem("amvfxCustomize") || "{}"));
  } catch (e) { return {}; }
}
/* Which element a panel-background path belongs in (desktop hero
   parity): anything else used to be stuffed into an <img> and
   vanish silently when it could not decode. */
function bgMediaKind(p) {
  var ext = String(p || "").split("?")[0].split(".").pop()
    .toLowerCase();
  if (["mp4", "webm", "mov", "m4v", "mkv", "avi"].indexOf(ext) >= 0)
    return "video";
  if (["png", "jpg", "jpeg", "gif", "webp", "bmp", "avif"]
      .indexOf(ext) >= 0)
    return "image";
  return "";
}
function saveCustomize(patch) {
  var c = loadCustomize();
  Object.keys(patch).forEach(function (k) {
    if (patch[k] === null) delete c[k]; else c[k] = patch[k]; });
  localStorage.setItem("amvfxCustomize", JSON.stringify(c));
  applyCustomize(c);
}
ACCENTS.forEach(function (pair) {
  // A real button: keyboard-focusable, named, pressed state (was a
  // click-only div, unreachable without a mouse).
  var s = document.createElement("button");
  s.type = "button"; s.className = "swatch";
  s.title = "Accent " + pair[0] + " / " + pair[1];
  s.setAttribute("aria-label", s.title);
  s.setAttribute("aria-pressed", "false");
  s.style.background = pair[0];  // flat single accent, no gradient
  s.addEventListener("click", function () { saveCustomize({accent: pair}); });
  $("accents").appendChild(s);
});
$("theme").addEventListener("change", function () {
  var theme = $("theme").value;
  saveCustomize({theme: theme,
                 accent: THEME_ACCENTS[theme] || null}); });
$("density").addEventListener("change", function () {
  saveCustomize({density: $("density").value}); });
$("animations").addEventListener("change", function () {
  saveCustomize({animations: $("animations").checked}); });
$("matchHost").addEventListener("change", function () {
  saveCustomize({matchHost: $("matchHost").checked}); });
// AE brightness changed while the panel is open: CEP fires
// ThemeColorChanged (com.adobe.csxs.events.ThemeColorChanged);
// re-read appSkinInfo instead of keeping the launch-time colour
// until the panel restarts. No-op unless Match-host is on.
try {
  cs.addEventListener(CSInterface.THEME_COLOR_CHANGED_EVENT,
    function () { applyCustomize(loadCustomize()); });
} catch (e) { /* older host without the event: launch colour */ }
// OS reduced-motion toggled while the panel is open: motionOff reads
// the query live but nothing re-applied it, so the background video
// kept playing (or stayed paused) until the next customize save.
if (reducedMotionQuery && reducedMotionQuery.addEventListener)
  reducedMotionQuery.addEventListener("change", function () {
    applyCustomize(loadCustomize()); });
var currentBgPath = null;
function setBackground(p, silent) {
  // applyCustomize runs on every customize save; rebuilding the bg
  // element each time restarted the background loop (and re-decoded
  // the clip) on every accent/theme click. Only a path change
  // rebuilds; motion toggles pause/play the existing element above.
  if (p === currentBgPath) {
    if (!silent) saveCustomize({bg: p});
    return;
  }
  currentBgPath = p;
  var box = $("bgMedia"); box.innerHTML = "";
  var note = $("bgNote");
  if (note) note.textContent = "";
  if (p && !bgMediaKind(p)) {
    // Unsupported type: name it instead of feeding it to an <img>
    // that silently shows nothing over the theme background.
    if (note) note.textContent = "Panel background not shown: " +
      p + " \u2014 use mp4/webm/mov/m4v/mkv/avi, " +
      "png/jpg/gif/webp/bmp/avif.";
  } else if (p) {
    if (bgMediaKind(p) === "video") {
      var autoplay = motionOff(loadCustomize()) ? "" : " autoplay";
      box.innerHTML = '<video' + autoplay +
        ' loop muted src="' + fileUrl(p) + '"></video>';
    }
    else box.innerHTML = '<img src="' + fileUrl(p) + '">';
    // A moved/deleted bg file (or undecodable codec) must not
    // leave a broken-image glyph floating over the panel, and
    // must not vanish silently either: hide it, keep the theme
    // background, and say why in Customize.
    var media = box.firstChild;
    if (media) {
      media.addEventListener("error", function () {
        media.style.display = "none";
        var n = $("bgNote");
        if (n) n.textContent = "Panel background not shown: " +
          p + " \u2014 the file could not be loaded or decoded. " +
          "Check it still exists at that path (for video, that " +
          "its codec plays in a browser).";
      });
      var clearNote = function () {
        var n = $("bgNote");
        if (n && currentBgPath === p) n.textContent = "";
      };
      media.addEventListener("load", clearNote);
      media.addEventListener("canplay", clearNote);
    }
  }
  if (!silent) saveCustomize({bg: p});
}

if (reducedMotionQuery && reducedMotionQuery.addEventListener) {
  reducedMotionQuery.addEventListener("change", function () {
    applyCustomize(loadCustomize()); });
}


/* ---------- Color Correction bridge (v0.263.0) ----------
 * Minimal honest bridge to the desktop Color Correction studio:
 * open a job's saved stack (effects_stack.json) or a stack
 * preset (built-ins below, mirrored from amvfx/effects.py
 * BUILTIN_STACK_PRESETS and pinned by test, plus your saved
 * presets from ~/.amvfx/effect_stacks.json), inspect its layers,
 * and apply it to the active comp as ONE adjustment layer.
 * The host adds a record-only opacity slider per layer and,
 * where a credible built-in AE equivalent exists, that effect
 * at AE defaults -- AMVFX parameter values, blend modes,
 * targets and pass-aware behaviour are NOT translated (the
 * notes say so per layer). The exact grade still comes from
 * Render / Export in the desktop Color Correction tab. */
var CC_BUILTIN_PRESETS = {"Clean Anime": [{"effect_id": "clean.denoise", "params": {"method": "despeckle", "strength": 0.5}}, {"effect_id": "clean.edge_clean", "params": {"erode": 1, "feather": 1, "decontaminate": 0.6}}, {"effect_id": "colour.lift_gamma_gain", "params": {"gain_r": 1.05, "gain_g": 1.02, "gain_b": 1.08}}, {"effect_id": "fx.bloom", "params": {"threshold": 0.7, "strength": 0.4}}], "Window Light": [{"effect_id": "fx.halation", "params": {"strength": 0.5}}, {"effect_id": "fx.bloom", "params": {"threshold": 0.55, "strength": 0.7}}, {"effect_id": "colour.qualifier", "params": {"hue_center": 35, "hue_width": 70, "saturation": 1.3, "brightness": 0.05}}], "Night Grade": [{"effect_id": "colour.lift_gamma_gain", "params": {"lift_b": 0.06, "gain_r": 0.9, "gain_b": 1.1}}, {"effect_id": "colour.hue_vs", "params": {"sat_points": [[0, 0.7], [120, 0.8], [240, 1.3]]}}, {"effect_id": "clean.deband", "params": {"strength": 0.5}}], "Anime Clean": [{"effect_id": "clean.denoise", "params": {"method": "despeckle", "strength": 0.4}}, {"effect_id": "colour.balance", "params": {"saturation": 1.15, "vibrance": 0.2}}, {"effect_id": "colour.curves", "params": {"master": [[0, 0.02], [0.5, 0.52], [1, 0.98]]}}, {"effect_id": "fx.detail", "params": {"sharpen": 0.35}}], "Neon Night": [{"effect_id": "colour.lift_gamma_gain", "params": {"lift_b": 0.08, "lift_r": 0.02, "gain_r": 0.92, "gain_b": 1.18}}, {"effect_id": "colour.qualifier", "params": {"hue_center": 300, "hue_width": 90, "saturation": 1.6, "brightness": 0.04}}, {"effect_id": "colour.qualifier", "params": {"hue_center": 190, "hue_width": 80, "saturation": 1.5, "brightness": 0.03}}, {"effect_id": "fx.bloom", "params": {"threshold": 0.45, "strength": 0.85, "tint": "#ff66cc"}}, {"effect_id": "clean.deband", "params": {"strength": 0.6}}], "Sunset Film": [{"effect_id": "colour.balance", "params": {"temperature": 0.45, "saturation": 1.2}}, {"effect_id": "colour.split_toning", "params": {"shadow_strength": 0.35, "highlight_strength": 0.55, "shadow_color": "#33477d", "highlight_color": "#ffb347"}}, {"effect_id": "colour.look", "params": {"sepia": 0.18, "teal_orange": 0.25}}, {"effect_id": "fx.halation", "params": {"strength": 0.45}}, {"effect_id": "fx.grain", "params": {"amount": 0.18}}], "Horror": [{"effect_id": "colour.exposure", "params": {"exposure": 0.82, "contrast": 1.3}}, {"effect_id": "colour.balance", "params": {"temperature": -0.35, "tint": 0.25, "saturation": 0.55}}, {"effect_id": "colour.tone", "params": {"shadows_lift": -0.35, "blacks": -0.3, "highlights": -0.2}}, {"effect_id": "fx.vignette", "params": {"strength": 0.75, "size": 0.55}}, {"effect_id": "fx.grain", "params": {"amount": 0.3}}], "Mono Ink": [{"effect_id": "colour.channels", "params": {"mode": "grayscale", "amount": 1.0}}, {"effect_id": "colour.curves", "params": {"master": [[0, 0.0], [0.35, 0.28], [0.7, 0.78], [1, 1.0]]}}, {"effect_id": "fx.detail", "params": {"sharpen": 0.5, "clarity": 0.35}}, {"effect_id": "fx.grain", "params": {"amount": 0.22, "mono": true}}], "Pastel Dream": [{"effect_id": "colour.lift_gamma_gain", "params": {"lift_r": 0.05, "lift_g": 0.04, "lift_b": 0.07, "gamma_r": 1.08, "gamma_g": 1.08, "gamma_b": 1.08}}, {"effect_id": "colour.balance", "params": {"saturation": 0.85, "vibrance": 0.3}}, {"effect_id": "fx.diffusion", "params": {"strength": 0.4}}, {"effect_id": "fx.bloom", "params": {"threshold": 0.6, "strength": 0.45}}], "Golden Hour": [{"effect_id": "colour.balance", "params": {"temperature": 0.6, "saturation": 1.25, "vibrance": 0.25}}, {"effect_id": "colour.qualifier", "params": {"hue_center": 40, "hue_width": 80, "saturation": 1.45, "brightness": 0.06}}, {"effect_id": "fx.halation", "params": {"strength": 0.55}}, {"effect_id": "fx.bloom", "params": {"threshold": 0.55, "strength": 0.5, "tint": "#ffcc88"}}], "Teal Blockbuster": [{"effect_id": "colour.look", "params": {"teal_orange": 0.65, "bleach_bypass": 0.15}}, {"effect_id": "colour.exposure", "params": {"contrast": 1.22}}, {"effect_id": "colour.split_toning", "params": {"shadow_strength": 0.5, "highlight_strength": 0.3, "shadow_color": "#0f4c5c", "highlight_color": "#f4a261"}}, {"effect_id": "fx.vignette", "params": {"strength": 0.4}}]};
var ccCurrentStack = null;  // {name, source, layers}
function ccUserPresets() {
  var presets = {};
  if (!node) return presets;
  try {
    var data = JSON.parse(node.fs.readFileSync(
      node.os.homedir() + "/.amvfx/effect_stacks.json", "utf8"));
    if (data && data.presets && typeof data.presets === "object")
      presets = data.presets;
  } catch (e) { /* no saved presets yet */ }
  return presets;
}
function ccAllPresets() {
  var all = {}, name;
  for (name in CC_BUILTIN_PRESETS) all[name] = CC_BUILTIN_PRESETS[name];
  var user = ccUserPresets();
  for (name in user) all[name] = user[name];
  return all;
}
function ccNormalizeLayers(raw) {
  // Accept schema-v2 documents ({layers:[...]}), bare layer
  // lists (v1 / presets) and preset entries; keep only the
  // fields the host bridge records.
  var list = Array.isArray(raw) ? raw
    : (raw && Array.isArray(raw.layers) ? raw.layers : null);
  if (!list) return null;
  var layers = [];
  list.slice(0, 64).forEach(function (entry) {
    if (!entry || typeof entry !== "object") return;
    var id = String(entry.effect_id || entry.id || "");
    if (!id) return;
    var opacity = typeof entry.opacity === "number" ? entry.opacity
      : (typeof entry.mix === "number" ? entry.mix : 1);
    layers.push({
      effect_id: id,
      name: String(entry.name || id).slice(0, 80),
      enabled: entry.enabled !== false,
      opacity: Math.min(1, Math.max(0, opacity)),
      blend: String(entry.blend || "normal"),
      target: String(entry.target || "frame"),
      params: (entry.params && typeof entry.params === "object")
        ? entry.params : {}
    });
  });
  return layers;
}
function ccRenderStackList() {
  var box = $("ccStackList");
  box.innerHTML = "";
  if (!ccCurrentStack) {
    box.innerHTML = '<p class="hint emptyState">No stack open ' +
      'yet — open a saved stack or load a preset above.</p>';
    return;
  }
  var head = document.createElement("p");
  head.className = "hint";
  head.textContent = ccCurrentStack.name + " — " +
    ccCurrentStack.layers.length + " layer(s) from " +
    ccCurrentStack.source;
  box.appendChild(head);
  ccCurrentStack.layers.forEach(function (layer, i) {
    var row = document.createElement("div");
    row.className = "passRow";
    var params = Object.keys(layer.params).map(function (k) {
      var v = layer.params[k];
      return k + "=" + (typeof v === "object"
        ? JSON.stringify(v) : String(v));
    }).join(", ");
    row.textContent = (i + 1) + ". " + layer.name + " (" +
      layer.effect_id + ")" + (layer.enabled ? "" : " [bypassed]") +
      " · " + Math.round(layer.opacity * 100) + "%" +
      (layer.blend !== "normal" ? " · " + layer.blend : "") +
      (layer.target !== "frame" ? " · target " + layer.target : "") +
      (params ? " · " + params : "");
    box.appendChild(row);
  });
}
function ccRefreshPresets() {
  var sel = $("ccPreset");
  var keep = sel.value;
  sel.innerHTML = "";
  var presets = ccAllPresets();
  Object.keys(presets).sort().forEach(function (name) {
    var opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name +
      (CC_BUILTIN_PRESETS[name] &&
       !ccUserPresets()[name] ? " (built-in)" : "");
    sel.appendChild(opt);
  });
  if (keep && presets[keep]) sel.value = keep;
}
function ccOpenSavedStack() {
  var dir = expandHome($("ccJobDir").value.trim() ||
                       $("jobDir").value.trim());
  if (!dir) {
    status("Pick the job folder that holds effects_stack.json " +
           "(Save stack to job in the desktop Color Correction " +
           "tab writes it).", "err");
    return;
  }
  if (!node) {
    status("Node unavailable in panel — cannot read the saved " +
           "stack. Reinstall the AMVFX extension.", "err");
    return;
  }
  var path = dir.replace(/[\\/]+$/, "") + "/effects_stack.json";
  var doc;
  try {
    doc = JSON.parse(node.fs.readFileSync(path, "utf8"));
  } catch (e) {
    status("No readable effects_stack.json in " + dir + " (" +
           e.message + "). Save the stack from the desktop " +
           "Color Correction tab first.", "err");
    return;
  }
  if (doc && !Array.isArray(doc) && doc.kind &&
      doc.kind !== "amvfx-effects-stack") {
    status(path + " is not an AMVFX effects stack document.",
           "err");
    return;
  }
  var layers = ccNormalizeLayers(doc);
  if (!layers || !layers.length) {
    status("Saved stack in " + dir + " has no layers.", "err");
    return;
  }
  ccCurrentStack = {
    name: (doc && doc.name) || "Saved stack",
    source: path, layers: layers };
  ccRenderStackList();
  status("Opened saved stack: " + layers.length +
         " layer(s). Apply puts it on an adjustment layer in " +
         "the active comp (record-only values; see the note " +
         "above).", "ok");
}
function ccLoadPreset() {
  var name = $("ccPreset").value;
  var presets = ccAllPresets();
  var layers = ccNormalizeLayers(presets[name]);
  if (!name || !layers || !layers.length) {
    status("Pick a stack preset first (Refresh presets " +
           "re-reads ~/.amvfx/effect_stacks.json).", "err");
    return false;
  }
  ccCurrentStack = { name: name, source: "stack preset",
                     layers: layers };
  ccRenderStackList();
  return true;
}
function ccApplyToComp() {
  if (!ccCurrentStack) {
    status("Open a saved stack or load a preset first.", "err");
    return;
  }
  status("Applying “" + ccCurrentStack.name +
         "” to the active comp…");
  host("amvfxApplyColorStackJson", {
    name: ccCurrentStack.name,
    source: ccCurrentStack.source,
    layers: ccCurrentStack.layers
  }, function (res) {
    var out = hostResult(res);
    if (out !== null) status(out, "ok");
  });
}
$("pickCcJob").addEventListener("click", function () {
  pick("folder", "ccJobDir", function () { ccOpenSavedStack(); });
});
$("ccOpenStack").addEventListener("click", ccOpenSavedStack);
$("ccRefreshPresets").addEventListener("click", function () {
  ccRefreshPresets();
  status("Stack presets refreshed (" +
         Object.keys(ccAllPresets()).length + " available).");
});
$("ccLoadPreset").addEventListener("click", function () {
  if (ccLoadPreset())
    status("Loaded preset “" + ccCurrentStack.name + "” (" +
           ccCurrentStack.layers.length + " layer(s)).");
});
$("ccApplyPreset").addEventListener("click", function () {
  if (ccLoadPreset()) ccApplyToComp();
});
$("ccApplyStack").addEventListener("click", ccApplyToComp);
ccRefreshPresets();
ccRenderStackList();


/* ---------- init ---------- */
$("amvfxDir").value = detectInstallDir();
applyRemembered(remembered);
if (cohereProfile()) saveRemembered();
renderLights();
applyCustomize(loadCustomize());
engineCheck();
var savedJob = localStorage.getItem("amvfxJobDir");
if (savedJob && exists(savedJob)) setJobDir(savedJob);
if (node && !state.jobDir) {
  try {
    var last = JSON.parse(node.fs.readFileSync(
      node.os.homedir() + "/.amvfx/settings.json", "utf8"));
    if (last && last.last_job_dir && exists(last.last_job_dir))
      setJobDir(last.last_job_dir);
  } catch (e) {}
}
status(state.jobDir ? "Ready — last job loaded. Open Relight Studio."
                    : "Ready. Pick a clip and generate passes, or import a passes folder.");
})();
