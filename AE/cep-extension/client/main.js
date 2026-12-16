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
               "horror_red","golden_hour"];
var isWin = navigator.platform.indexOf("Win") !== -1;
var state = { jobDir: "", frame: 0, frameCount: 0, selStart: -1, selEnd: -1,
              lights: defaultLights(), busy: false };

function defaultLights() {
  return [
    {name:"key", enabled:true, azimuth:315, elevation:45, intensity:1.6,
     color:"#ffd9a8", kind:"point", x:0, y:0},
    {name:"fill", enabled:true, azimuth:45, elevation:20, intensity:0.55,
     color:"#a8c8ff", kind:"point", x:0, y:0},
    {name:"rim", enabled:true, azimuth:180, elevation:35, intensity:1.1,
     color:"#ffffff", kind:"rim", x:0, y:0},
    {name:"back", enabled:false, azimuth:180, elevation:10, intensity:0.8,
     color:"#ff88cc", kind:"point", x:0, y:0}
  ];
}
var LOOK = [
  ["exposure","Exposure",0.2,2.5,0.01,1], ["cel_steps","Cel steps",0,6,1,3],
  ["contrast","Contrast",0.5,1.8,0.01,1],
  ["glow_strength","Rays / glow",0,1.5,0.01,0.25],
  ["specular_strength","Specular",0,2,0.01,1],
  ["shadow_strength","Cast shadows",0,1,0.01,0.45],
  ["rim_strength","Rim glow",0,1,0.01,0.35],
  ["ambient_intensity","Ambient",0,1,0.01,0.22]
];
var look = {}; LOOK.forEach(function (l) { look[l[0]] = l[5]; });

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

/* Run the local engine, streaming output; cb(err, tail). */
function runEngine(args, label, cb) {
  if (state.busy) { status("Another AMVFX job is already running.", "err"); return; }
  if (!node) { status("Node unavailable in panel — cannot run engine.", "err"); return; }
  var dir = expandHome($("amvfxDir").value.trim());
  if (!exists(dir + "/amvfx/__init__.py")) { engineCheck(); return; }
  state.busy = true; progress(2); $("log").textContent = "";
  status(label + "…");
  var child;
  try {
    child = node.cp.spawn(pythonCmd(), args,
      { cwd: dir, windowsHide: true });
  } catch (e) {
    state.busy = false; progress(null);
    status("Could not start Python (“" + pythonCmd() + "”): " + e.message +
           ". Set the Python field to your AMVFX venv python.", "err");
    return;
  }
  var tail = "";
  function onData(d) {
    var t = String(d); tail = (tail + t).slice(-4000); logLine(t);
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
    if (err) { progress(null); cb(err, tail); return; }
    if (code === 0) { progress(100);
      setTimeout(function(){progress(null);}, 600); cb(null, tail); }
    else { progress(null);
      status(label + " failed (exit " + code + "). Last output:\n" +
             tail.split("\n").slice(-6).join("\n"), "err");
      cb(new Error("exit " + code), tail); }
  }
  child.on("error", function (e) {
    status(label + " failed to start: " + e.message, "err"); finish(e);
  });
  child.on("close", function (code) { finish(null, code); });
}

/* ---------- tabs ---------- */
Array.prototype.forEach.call(document.querySelectorAll("#tabs button"),
  function (b) {
    b.addEventListener("click", function () { showTab(b.dataset.tab); });
  });
function showTab(name) {
  Array.prototype.forEach.call(document.querySelectorAll("#tabs button"),
    function (b) { b.classList.toggle("active", b.dataset.tab === name); });
  Array.prototype.forEach.call(document.querySelectorAll(".tab"),
    function (s) { s.classList.toggle("active", s.id === "tab-" + name); });
  if (name === "library") loadLibrary();
  if (name === "studio") refreshStage();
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
    state.selStart = state.selEnd = -1; previewSource(p); }); });
$("pickJob").addEventListener("click", function () {
  pick("folder", "jobDir", function (p) { setJobDir(p); }); });
$("pickBg").addEventListener("click", function () {
  pick("file", "bgPath", function (p) { setBackground(p); }); });
$("clearBg").addEventListener("click", function () {
  $("bgPath").value = ""; setBackground(""); });
$("amvfxDir").addEventListener("change", engineCheck);
$("src").addEventListener("change", function () {
  state.selStart = state.selEnd = -1; previewSource($("src").value.trim()); });
$("src").addEventListener("input", function () {
  // Typing a different path kept the timeline selection's frame
  // range, trimming the new clip to the old layer's in/out.
  state.selStart = state.selEnd = -1; });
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
  if (/\.(mp4|mov|webm|m4v)$/i.test(p)) {
    box.innerHTML = '<video controls loop muted src="' + fileUrl(p) + '"></video>';
  } else if (/\.(png|jpe?g|gif|webp)$/i.test(p)) {
    box.innerHTML = '<img src="' + fileUrl(p) + '">';
  } else box.classList.add("hidden");
}

/* ---------- generate ---------- */
var chosen = {};
PASSES.forEach(function (p) {
  chosen[p] = true;
  var chip = document.createElement("button");
  chip.className = "chip on"; chip.textContent = p; chip.type = "button";
  chip.addEventListener("click", function () {
    chosen[p] = !chosen[p]; chip.classList.toggle("on", chosen[p]);
    cohereProfile(); });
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
      previewSource(info.path);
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
$("gen").addEventListener("click", function () {
  var src = $("src").value.trim();
  if (!src) { status("Pick a source clip first (Browse or selected clip).", "err"); return; }
  cohereProfile();
  var passes = PASSES.filter(function (p) { return chosen[p]; });
  if (!passes.length) { status("Choose at least one pass.", "err"); return; }
  var out = outFolderFor(src);
  var args = ["-m", "amvfx", src, "--out", out,
              "--profile", $("profile").value,
              "--speed-profile", $("speedProfile").value,
              "--passes", passes.join(",")];
  if (state.selStart >= 0 && state.selEnd > state.selStart)
    args = args.concat(["--start-frame", String(state.selStart),
                        "--end-frame", String(state.selEnd)]);
  runEngine(args, "Generating passes", function (err, tail) {
    if (err) return;
    if (!exists(out + "/manifest.json")) {
      status("Generation finished without manifest.json in " + out +
             " — NOT done. Engine output:\n" +
             String(tail || "").split("\n").slice(-6).join("\n"), "err");
      return;
    }
    setJobDir(out);
    status("Passes generated in " + out, "ok");
    if ($("autoImport").checked) importJob(out, false);
    showTab("studio");
  });
});

/* ---------- import / library ---------- */
/* Output Module modes: sequence (png/jpg/tif), per-pass video
 * (mp4/mov/webm/mkv) or multi-layer EXR — the old PNG-or-.mp4 scan
 * reported ProRes/VP9/JPEG/TIFF/EXR jobs as "no passes". */
var SEQ_RE = /\.(png|jpe?g|tiff?|exr)$/i;
var VID_EXTS = ["mp4", "mov", "webm", "mkv"];
function readManifest(jobDir) {
  try {
    return JSON.parse(node.fs.readFileSync(jobDir + "/manifest.json", "utf8"));
  } catch (e) { return null; }
}
function seqFiles(dir) {
  try {
    return node.fs.readdirSync(dir)
      .filter(function (f) { return SEQ_RE.test(f); }).sort();
  } catch (e) { return []; }
}
function passMovie(jobDir, name, manifest) {
  var declared = (manifest && manifest.exports &&
                  manifest.exports.video_files) || [];
  for (var i = 0; i < declared.length; i++)
    if (declared[i].indexOf(name + ".") === 0 &&
        exists(jobDir + "/" + declared[i]))
      return jobDir + "/" + declared[i];
  for (var j = 0; j < VID_EXTS.length; j++) {
    var p = jobDir + "/" + name + "." + VID_EXTS[j];
    if (exists(p)) return p;
  }
  return "";
}
function scanPasses(jobDir) {
  var found = [];
  if (!node || !jobDir) return found;
  var manifest = readManifest(jobDir);
  PASSES.concat(["relit"]).forEach(function (name) {
    try {
      if (seqFiles(jobDir + "/" + name).length ||
          passMovie(jobDir, name, manifest))
        found.push(name);
    } catch (e) {}
  });
  if (seqFiles(jobDir + "/exr").length) found.push("exr");
  return found;
}
function setJobDir(p) {
  state.jobDir = p || "";
  if (p) localStorage.setItem("amvfxJobDir", p);
  if (p) $("jobDir").value = p;
  var found = scanPasses(p);
  $("passList").innerHTML = PASSES.map(function (name) {
    return '<span class="passTag' + (found.indexOf(name) >= 0 ? " found" : "") +
           '">' + name + "</span>";
  }).join("");
  state.frameCount = 0;
  if (node && p) {
    var manifest = readManifest(p);
    state.frameCount = (manifest && manifest.frames) ||
      seqFiles(p + "/source").length ||
      seqFiles(p + "/exr").length;
  }
  $("frameScrub").max = Math.max(0, state.frameCount - 1);
  state.frame = Math.min(state.frame, Math.max(0, state.frameCount - 1));
  updateFrameLabel();
  return found;
}
function ensureJobDir(cb) {
  var dir = state.jobDir || $("jobDir").value.trim() ||
            localStorage.getItem("amvfxJobDir") || "";
  if (dir && scanPasses(dir).length) { setJobDir(dir); cb(dir); return; }
  status("No generated job yet — pick the passes folder (…_amvfx).");
  host("amvfxPickFolder", {}, function (res) {
    var p = hostResult(res); if (p === null || !p) return;
    setJobDir(p); cb(p);
  });
}
function importJob(jobDir, relightComp) {
  if (!jobDir) { ensureJobDir(function (d) { importJob(d, relightComp); }); return; }
  var found = scanPasses(jobDir);
  if (!found.length) {
    status("No passes found in “" + jobDir + "”. Expected subfolders like " +
           "source/ alpha/ depth/, per-pass movies (.mp4/.mov/.webm/.mkv) " +
           "or an exr/ sequence. Generate passes first, or pick the " +
           "…_amvfx folder.", "err"); return;
  }
  status("Importing " + found.join(", ") + "…");
  host(relightComp ? "amvfxImportRelightJson" : "amvfxImportFolderJson",
       { jobDir: jobDir, settings: relightSettings() }, function (res) {
    var name = hostResult(res); if (name === null) return;
    status("Imported into comp “" + name + "”.", "ok");
  });
}
$("imp").addEventListener("click", function () {
  importJob($("jobDir").value.trim(), false); });
$("impRelight").addEventListener("click", function () {
  importJob($("jobDir").value.trim(), true); });
$("openStudio1").addEventListener("click", function () { showTab("studio"); });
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
    card.querySelector("span").textContent =
      (en.frames || (manifest && manifest.frames) || "?") + " frames · " +
      (en.resolution || "") + (mode ? " · " + mode : "") + " · " +
      String(en.time || "").slice(0, 10);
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

/* ---------- relight studio ---------- */
function relightSettings() {
  var s = { style: $("relStyle").value, lights: state.lights };
  LOOK.forEach(function (l) { s[l[0]] = look[l[0]]; });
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
  catch (e) { status("Preview failed to start: " + e.message, "err"); return; }
  previewChild = child;
  var out = "", err = "";
  child.stdout.on("data", function (d) { out += d; });
  child.stderr.on("data", function (d) { err += d; });
  child.on("close", function (code2) {
    if (previewChild === child) previewChild = null;
    if (seq !== previewSeq) return;  // a newer drag superseded this
    if (code2 !== 0) {
      status("Live preview failed: " +
        (err.split("\n").filter(Boolean).pop() || "engine error") +
        " (showing source frame)", "err");
      var srcFiles = seqFiles(state.jobDir + "/source");
      if (srcFiles.length)
        $("stageImg").src = fileUrl(state.jobDir + "/source/" +
          srcFiles[Math.min(state.frame, srcFiles.length - 1)]);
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

/* light handles: x -> azimuth, y -> elevation */
function handlePos(light) {
  return { x: 50 + 42 * Math.sin(light.azimuth * Math.PI / 180),
           y: 50 - 42 * Math.sin(light.elevation * Math.PI / 180) };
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
      function move(e2) {
        var r = $("stage").getBoundingClientRect();
        var nx = Math.max(-1, Math.min(1, ((e2.clientX - r.left) / r.width) * 2 - 1));
        var ny = Math.max(-1, Math.min(1, 1 - ((e2.clientY - r.top) / r.height) * 2));
        light.azimuth = Math.round(Math.asin(Math.max(-1, Math.min(1, nx / 0.84))) * 180 / Math.PI);
        if (light.azimuth < 0) light.azimuth += 360;
        light.elevation = Math.round(Math.asin(Math.max(-1, Math.min(1, ny / 0.84))) * 180 / Math.PI);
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
    x: 0, y: 0 });
  markCustom(); renderLights(); refreshStage();
  status("Light added — drag its handle on the preview.", "ok");
});
LOOK.forEach(function (spec) {
  $("lookSliders").appendChild(sliderRow(spec[1], spec[2], spec[3],
    spec[4], spec[5], function (v) {
      look[spec[0]] = v; markCustom(); refreshStage(); }));
});
$("relStyle").addEventListener("change", function () {
  markCustom(); refreshStage(); });
function applyPresetChoice() {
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
      // Controls null must describe the render that just happened:
      // the engine's own relight_settings.json, not stale sliders
      // (for a preset the sliders never held the look at all).
      try {
        var rec = JSON.parse(node.fs.readFileSync(
          jobDir + "/relight_settings.json", "utf8"));
        if (rec && rec.settings) settings = rec.settings;
      } catch (e2) {}
      host("amvfxImportRelitJson",
           { jobDir: jobDir, settings: settings },
           function (res) {
             var name = hostResult(res); if (name === null) return;
             status("Relit frames imported into comp “" + name + "”.", "ok");
           });
    });
});
$("relBuild").addEventListener("click", function () {
  if (activePreset())
    status("Building the comp with the Custom slider values — " +
           "preset “" + activePreset() + "” applies to preview/" +
           "render; render it to import the preset look.");
  importJob(state.jobDir || $("jobDir").value.trim() ||
            localStorage.getItem("amvfxJobDir") || "", true); });

/* ---------- third-party plugins (WIP) ---------- */
function renderPluginReport(report) {
  var box = $("pluginResults"); box.innerHTML = "";
  if (!report || !report.plugins) return;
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
        try { localStorage.setItem("amvfxPluginReport",
                                   JSON.stringify(report)); } catch (e4) {}
        renderPluginReport(report);
        var n = (report.summary && report.summary.detected || []).length;
        status("Plugin detection done — " + n + " plugin(s) detected, " +
               (report.summary.presets_available || []).length +
               " extra preset(s) unlocked.", "ok");
      });
  });
});
try { renderPluginReport(JSON.parse(
        localStorage.getItem("amvfxPluginReport") || "null")); }
catch (e) {}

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
var appliedBgPath = null; // last bg value WE wrote into the field
function applyCustomize(c) {
  document.body.dataset.theme = c.theme || "midnight";
  document.body.dataset.density = c.density || "cozy";
  document.body.classList.toggle("no-anim", motionOff(c));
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
  if (["mp4", "webm", "mov", "m4v", "mkv"].indexOf(ext) >= 0)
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
  s.style.background = "linear-gradient(135deg," + pair[0] + "," + pair[1] + ")";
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
      p + " \u2014 use mp4/webm/mov/m4v/mkv, " +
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

/* ---------- init ---------- */
$("amvfxDir").value = detectInstallDir();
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
                    : "Ready. Pick a clip and Generate, or Import a passes folder.");
})();
