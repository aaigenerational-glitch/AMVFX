/*
 * AMVFX for After Effects - ScriptUI dockable panel.
 *
 * Install: copy this file to
 *   (Windows) C:\Program Files\Adobe\Adobe After Effects <ver>\Support Files\Scripts\ScriptUI Panels\
 *   (macOS)   /Applications/Adobe After Effects <ver>/Scripts/ScriptUI Panels/
 * then restart AE and open Window > AMVFX_Panel.jsx.
 *
 * What it does:
 *   1. Runs your local AMVFX install (python -m amvfx ...) on a source
 *      image/video you pick - or on the clip currently SELECTED in the
 *      timeline ("Use Selected Clip"): a footage layer resolves to its
 *      file on disk, and a composition (precomp) is rendered to a temp
 *      movie through the render queue first. The layer's in/out points
 *      are honoured: generation is trimmed to that range
 *      (--start-frame/--end-frame) instead of the whole file.
 *      AE pauses while the passes generate.
 *   2. Imports the generated passes (PNG sequences / MP4s / EXR sequence)
 *      and builds a comp with the source plate at the bottom and every
 *      pass stacked above it, named and ready for relight/comp work.
 *   3. Anime Relight: presets + per-light settings shading with ALL
 *      passes (normal/basecolor/roughness/metallic/specular/ao/alpha/
 *      depth - not depth alone); builds a comp with a controls null,
 *      or renders the relit sequence via `python -m amvfx relight`
 *      and imports it. Settings JSON is shared with the app.
 */
(function (thisObj) {
    var PASSES = ["source", "alpha", "depth", "normal", "basecolor",
                  "roughness", "metallic", "specular", "ao"];
    var isWin = ($.os.indexOf("Windows") !== -1);

    // Quote a path for the shell command: strip embedded double quotes
    // (a " in a folder name would break the cmd /c quoting) and wrap
    // the rest in double quotes, so paths with spaces work.
    function q(p) { return '"' + String(p).replace(/"/g, "") + '"'; }

    // Comp name for a built pass comp: "AMVFX_<source-stem>", e.g.
    // source "shot01.mp4" -> "AMVFX_shot01". (Was "AMVFX_" + the first
    // imported layer's name, which produced "AMVFX_AMVFX_source".)
    // Effective playback rate of a job manifest: exports.fps
    // (v0.185.0+), else the request fingerprint's export_fps
    // (pre-v0.185.0 jobs recorded the SOURCE rate in manifest.fps
    // while encoding pass movies at the export rate), else
    // manifest.fps. 0 = unknown. Mirrors amvfxManifestFps in the
    // CEP host and pipeline.manifest_fps.
    function amvfxManifestFps(manifest) {
        if (!manifest) return 0;
        var fps = parseFloat((manifest.exports || {}).fps);
        if (fps > 0) return fps;
        fps = parseFloat((manifest.request || {}).export_fps);
        if (fps > 0) return fps;
        fps = parseFloat(manifest.fps);
        return fps > 0 ? fps : 0;
    }
    function amvfxReadManifest(jobDir) {
        try {
            var f = new File(jobDir + "/manifest.json");
            if (!f.exists) return null;
            f.encoding = "UTF-8";
            if (!f.open("r")) return null;
            var text = f.read(); f.close();
            return (typeof JSON !== "undefined" && JSON.parse)
                ? JSON.parse(text) : eval("(" + text + ")");
        } catch (e) { return null; }
    }

    function amvfxReadJsonFile(jobDir, name) {
        try {
            var f = new File(jobDir + "/" + name);
            if (!f.exists) return null;
            f.encoding = "UTF-8";
            if (!f.open("r")) return null;
            var text = f.read(); f.close();
            return (typeof JSON !== "undefined" && JSON.parse)
                ? JSON.parse(text) : eval("(" + text + ")");
        } catch (e) { return null; }
    }
    function amvfxSeqExt(imageFormat) {
        return {png: "png", jpeg: "jpg", jpg: "jpg",
                tiff: "tif", tif: "tif"}[
            String(imageFormat || "").toLowerCase()] || "png";
    }

    function amvfxCompName(fileName) {
        var base = String(fileName || "").replace(/\.[^\.]+$/, "");
        base = base.replace(/[^\w\- ]+/g, "_").replace(/^\s+|\s+$/g, "");
        if (!base) base = "passes";
        return "AMVFX_" + base;
    }

    function buildUI(thisObj) {
        var pal = (thisObj instanceof Panel)
            ? thisObj
            : new Window("palette", "AMVFX", undefined, {resizeable: true});
        pal.orientation = "column";
        pal.alignChildren = ["fill", "top"];
        pal.spacing = 8;
        pal.margins = 10;

        pal.add("statictext", undefined, "AMVFX - VFX Passes Generator");
        var g1 = pal.add("group");
        g1.orientation = "column";
        g1.alignChildren = ["fill", "top"];
        g1.add("statictext", undefined, "AMVFX install folder:");
        // Installer default on Windows is %LOCALAPPDATA%\AMVFX
        // (was C:\AMVFX, where nothing is installed by default, so
        // Generate failed until the folder was corrected by hand).
        var defaultDir = "~/AMVFX";
        if (isWin) {
            var localAppData = $.getenv("LOCALAPPDATA");
            defaultDir = localAppData ? localAppData + "\\AMVFX"
                                      : "C:\\AMVFX";
        }
        var amvfxDir = g1.add("edittext", undefined, defaultDir);
        amvfxDir.characters = 42;
        var gPy = pal.add("group");
        gPy.add("statictext", undefined, "Python:");
        // The install's own venv python (deps live there); a bare
        // "py"/"python3" usually lacks them and failed generically.
        var pyCmd = gPy.add("edittext", undefined,
            defaultDir + (isWin ? "\\.venv\\Scripts\\python.exe"
                                : "/.venv/bin/python"));
        pyCmd.characters = 12;

        var g2 = pal.add("group");
        g2.add("statictext", undefined, "Source file:");
        var srcPath = g2.add("edittext", undefined, "");
        srcPath.characters = 30;
        var btnSrc = g2.add("button", undefined, "Browse...");
        btnSrc.onClick = function () {
            var f = File.openDialog("Pick an image or video");
            if (f) {
                srcPath.text = f.fsName;
                selRange = {start: -1, end: -1};  // hand-picked file: whole file
                status.text = "Source file picked (whole file).";
            }
        };
        // Frame range from the selected layer's in/out points; -1/-1
        // means "whole file" (set by "Use Selected Clip" below).
        var selRange = {start: -1, end: -1};
        srcPath.onChange = function () {
            // Hand-editing the path kept the timeline layer's
            // frame range and trimmed the new file to it.
            selRange = {start: -1, end: -1};
        };
        var btnSel = pal.add("button", undefined,
            "Use Selected Clip (timeline selection)");
        btnSel.onClick = function () {
            var r = resolveSelectedClip();
            if (r.error) { alert(r.error); return; }
            srcPath.text = r.path;
            selRange = {start: r.startFrame, end: r.endFrame};
            status.text = "Source from timeline: " + r.label +
                (r.startFrame >= 0
                    ? " (frames " + r.startFrame + "-" + (r.endFrame - 1) +
                      " of the source)"
                    : " (whole file)") +
                (r.note ? " " + r.note : "");
        };

        var g3 = pal.add("group");
        g3.add("statictext", undefined, "Profile:");
        var profile = g3.add("dropdownlist", undefined, ["lite", "gpu"]);
        profile.selection = 1; // gpu: all passes default on
        g3.add("statictext", undefined, "Speed:");
        var speedProfile = g3.add("dropdownlist", undefined,
            ["ultra", "speed", "balanced", "quality"]);
        speedProfile.selection = 2;

        var grp = pal.add("panel", undefined, "Passes");
        grp.orientation = "row";
        grp.alignChildren = "left";
        var checks = {};
        for (var i = 0; i < PASSES.length; i++) {
            checks[PASSES[i]] = grp.add("checkbox", undefined, PASSES[i]);
            checks[PASSES[i]].value = true;
        }

        var status = pal.add("statictext", undefined,
            "Ready. Generation runs locally; AE pauses meanwhile.");
        status.characters = 46;

        var btnGen = pal.add("button", undefined,
            "1) Generate Passes (local AMVFX)");
        var btnImp = pal.add("button", undefined,
            "2) Import Passes + Build Comp");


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
        function outFolder() {
            var src = new File(srcPath.text);
            var name = src.name;  // URI-encoded in ExtendScript
            try { name = decodeURI(name); } catch (e) {}
            var base = name.replace(/\.[^\.]+$/, "");
            return new Folder(src.parent.fsName + "/" +
                              amvfxSafeJobName(base));
        }

        btnGen.onClick = function () {
            if (!srcPath.text) { alert("Pick a source file first."); return; }
            if (!(new File(srcPath.text)).exists) {
                alert("Source file not found: " + srcPath.text +
                      " -- pick an existing clip.");
                return;
            }
            var chosen = [];
            for (var i = 0; i < PASSES.length; i++)
                if (checks[PASSES[i]].value) chosen.push(PASSES[i]);
            if (!chosen.length) {
                alert("Choose at least one pass to generate.");
                return;
            }
            // Coherence: GPU-only passes on lite auto-switch to gpu
            // (exit-2 error John hit in the CEP panel).
            var gpuOnly = ["basecolor", "roughness", "metallic",
                           "specular"];
            var blocked = [];
            for (var gi = 0; gi < gpuOnly.length; gi++)
                if (checks[gpuOnly[gi]].value) blocked.push(gpuOnly[gi]);
            if (blocked.length &&
                    profile.selection.text === "lite") {
                profile.selection = 1;
                status.text = "Profile switched lite -> gpu: " +
                    blocked.join(", ") + " need Marigold intrinsics.";
            }
            var out = outFolder();
            // A manifest from a PREVIOUS run must not certify this
            // one: generation could fail (wrong folder/python) and
            // the panel still said Done over the stale job.
            var priorManifest = new File(out.fsName + "/manifest.json");
            var priorStamp = priorManifest.exists
                ? priorManifest.modified.getTime() : 0;
            var cmd;
            var cd = 'cd /d ' + q(amvfxDir.text);
            var run = q(pyCmd.text) + ' -m amvfx ' + q(srcPath.text) +
                      ' --out ' + q(out.fsName) + ' --profile ' +
                      profile.selection.text +
                      ' --speed-profile ' + speedProfile.selection.text +
                      ' --passes ' +
                      chosen.join(",");
            // Trim to the selected layer's in/out points when set.
            if (selRange.start >= 0)
                run += " --start-frame " + selRange.start +
                       " --end-frame " + selRange.end;
            if (isWin) cmd = 'cmd /c "' + cd + " && " + run + '"';
            else cmd = 'cd ' + q(amvfxDir.text) + ' && ' + run;
            status.text = "Generating... (AE is paused)";
            pal.update();
            system.callSystem(cmd);
            var manifest = new File(out.fsName + "/manifest.json");
            if (manifest.exists &&
                    manifest.modified.getTime() > priorStamp)
                status.text = "Done: " + out.fsName;
            else {
                status.text = "Generation failed - no new manifest.json.";
                alert("AMVFX generation failed: no manifest.json in " +
                      out.fsName + ". Check the AMVFX install folder (" +
                      amvfxDir.text + ") and Python (" + pyCmd.text +
                      "), or use Window > Extensions > AMVFX, which " +
                      "shows the engine's actual error output.");
            }
        };

        btnImp.onClick = function () { buildPassComp(); };
        // Returns the comp it built (or null). Build Relight Comp
        // used to re-read app.project.activeItem after importing,
        // but addComp does not make the new comp active -- so the
        // relight rename/guide/controls landed on whatever comp
        // the user happened to have open, corrupting it, while the
        // real pass comp sat untouched.
        function buildPassComp() {
            var out = outFolder();
            if (!out.exists) {
                alert("No AMVFX output folder yet.");
                return null;
            }
            app.beginUndoGroup("AMVFX: import passes");
            var proj = app.project;
            var first = null, layers = [];
            // The manifest rate is truth: AE conforms image
            // sequences to a default fps (often 30) and this panel
            // used to build the comp at that default, silently
            // retiming every sequence job.
            var manifest = amvfxReadManifest(out.fsName);
            var jobFps = amvfxManifestFps(manifest);
            function importPass(name) {
                /* Manifest-declared mode is EXCLUSIVE (mirrors the
                 * CEP host + host_layout.py): sequence = declared
                 * format only, video = declared file only, EXR =
                 * layers in exr/. Stale output from an earlier
                 * export in another mode never substitutes.
                 * Filesystem scan is legacy/no-manifest only. */
                var exports_ = (manifest && manifest.exports) || {};
                var mode = String(exports_.output_mode || "")
                    .toLowerCase();
                var f = null, seq = false, ei, gi, got, files;
                function seqFiles(exts) {
                    var dir = new Folder(out.fsName + "/" + name);
                    if (!dir.exists) return [];
                    var found = [];
                    for (ei = 0; ei < exts.length; ei++) {
                        got = dir.getFiles("*." + exts[ei]) || [];
                        for (gi = 0; gi < got.length; gi++)
                            if (got[gi] instanceof File)
                                found.push(got[gi]);
                    }
                    found.sort(function (a, b) {
                        return a.name < b.name ? -1 : 1; });
                    return found;
                }
                if (manifest && mode === "exr") return null;
                if (manifest && mode === "video") {
                    var declared = exports_.video_files || [];
                    for (ei = 0; ei < declared.length && !f; ei++) {
                        var fn = String(declared[ei]);
                        if (fn.indexOf("/") !== -1 ||
                                fn.indexOf("\\") !== -1) continue;
                        if (fn.indexOf(name + ".") !== 0) continue;
                        var ext = fn.slice(name.length + 1)
                            .toLowerCase();
                        if (" mp4 mov webm mkv ".indexOf(
                                " " + ext + " ") === -1) continue;
                        var cand = new File(out.fsName + "/" + fn);
                        if (cand.exists) f = cand;
                    }
                } else if (manifest && mode === "sequence") {
                    files = seqFiles([amvfxSeqExt(
                        exports_.image_format)]);
                    if (files.length) {
                        f = files[0]; seq = files.length > 1;
                    }
                } else {
                    files = seqFiles(["png", "jpg", "jpeg", "tif",
                                      "tiff", "exr"]);
                    if (files.length) {
                        f = files[0]; seq = files.length > 1;
                    }
                    var vexts = ["mp4", "mov", "webm", "mkv"];
                    for (ei = 0; ei < vexts.length && !f; ei++) {
                        var movie = new File(out.fsName + "/" + name +
                                             "." + vexts[ei]);
                        if (movie.exists) f = movie;
                    }
                }
                if (!f) return null;
                var io = new ImportOptions(f);
                if (seq && io.canImportAs(ImportAsType.FOOTAGE))
                    io.sequence = true;
                var item = proj.importFile(io);
                item.name = "AMVFX_" + name;
                if (seq && jobFps > 0 && item.mainSource) {
                    try { item.mainSource.conformFrameRate = jobFps; }
                    catch (e) {}
                }
                return item;
            }
            var exports_ = (manifest && manifest.exports) || {};
            var mode = String(exports_.output_mode || "").toLowerCase();
            var declared = [], missing = [];
            var declaredRaw = (manifest && manifest.passes) || [];
            for (var di = 0; di < PASSES.length; di++)
                for (var dj = 0; dj < declaredRaw.length; dj++)
                    if (declaredRaw[dj] === PASSES[di])
                        declared.push(PASSES[di]);
            var wanted = declared.length ? declared : PASSES;
            var i, item;
            for (i = 0; i < wanted.length; i++) {
                item = importPass(wanted[i]);
                if (item) { layers.push(item); if (!first) first = item; }
                else if (declared.length && mode !== "exr")
                    missing.push(wanted[i]);
            }
            // multi-layer EXR sequence, if present
            var wantExr = !manifest || mode === "exr" ||
                exports_.exr_companion || exports_.multilayer_exr;
            var exrDir = new Folder(out.fsName + "/exr");
            if (wantExr && exrDir.exists) {
                var exrs = exrDir.getFiles("*.exr") || [];
                    exrs.sort(function (a, b) { return a.name < b.name ? -1 : 1; });
                if (exrs.length) {
                    var ioE = new ImportOptions(exrs[0]);
                    if (exrs.length > 1) ioE.sequence = true;
                    var exrItem = proj.importFile(ioE);
                    exrItem.name = "AMVFX_multilayer_EXR";
                    if (exrs.length > 1 && jobFps > 0 &&
                            exrItem.mainSource) {
                        try {
                            exrItem.mainSource.conformFrameRate = jobFps;
                        } catch (e) {}
                    }
                    // The EXR belongs in the comp like every pass:
                    // it used to be imported and orphaned in the
                    // project panel, and an EXR-primary job (no
                    // per-pass folders) failed with "No pass files
                    // found" despite the EXR sitting right there.
                    layers.push(exrItem);
                    if (!first) first = exrItem;
                } else if (mode === "exr") {
                    missing = declared.length ? declared : ["exr"];
                } else if (exports_.exr_companion ||
                           exports_.multilayer_exr) {
                    missing.push("exr");
                }
            } else if (mode === "exr") {
                missing = declared.length ? declared : ["exr"];
            }
            if (!first) {
                alert("No pass files found in " + out.fsName +
                    (missing.length
                        ? " (declared in the manifest but missing " +
                          "on disk: " + missing.join(", ") + ")"
                        : ""));
                app.endUndoGroup();
                return null;
            }
            var srcFile = new File(srcPath.text);
            var compFps = jobFps || first.frameRate || 30;
            var compDur = Math.max(first.duration || 0, 0);
            if (manifest && manifest.frames > 0)
                compDur = Math.max(compDur, manifest.frames / compFps);
            var comp = proj.items.addComp(amvfxCompName(srcFile.name),
                first.width, first.height, first.pixelAspect,
                Math.max(compDur, 1 / compFps), compFps);
            // source at the bottom, remaining passes stacked above it
            for (i = layers.length - 1; i >= 0; i--)
                comp.layers.add(layers[i]);
            status.text = "Comp built: " + comp.name + " (" +
                          layers.length + " pass layers @ " +
                          compFps + " fps)" +
                          (missing.length
                              ? " — missing declared pass(es): " +
                                missing.join(", ") +
                                " (re-export the job)"
                              : "");
            comp.openInViewer();
            app.endUndoGroup();
            return comp;
        }

        // ---------- Anime Relight (ALL passes, not depth alone) ----------
        var relPanel = pal.add("panel", undefined,
            "Anime Relight - all passes (normal/basecolor/roughness/" +
            "metallic/specular/ao/alpha/depth)");
        relPanel.orientation = "column";
        relPanel.alignChildren = ["fill", "top"];
        var REL_PRESETS = {
            "Studio Anime": {keyAz:315,keyEl:45,keyInt:1.6,keyCol:"#ffd9a8",fillInt:0.55,fillCol:"#a8c8ff",rimInt:1.1,rimCol:"#ffffff",amb:0.22,exp:1.0,cel:3,spec:1.0,ao:0.85,shadow:0.45,line:0.8},
            "Sunset": {keyAz:290,keyEl:18,keyInt:2.0,keyCol:"#ff9a3c",fillInt:0.4,fillCol:"#5a6cff",rimInt:1.6,rimCol:"#ffd23c",amb:0.18,exp:1.0,cel:3,spec:1.0,ao:0.85,shadow:0.45,line:0.8},
            "Neon Night": {keyAz:300,keyEl:25,keyInt:1.7,keyCol:"#00e5ff",fillInt:0.9,fillCol:"#ff2ea6",rimInt:1.8,rimCol:"#ff2ea6",amb:0.12,exp:1.0,cel:0,spec:1.4,ao:0.85,shadow:0.45,line:0.8},
            "Moonlight": {keyAz:330,keyEl:60,keyInt:1.3,keyCol:"#bcd4ff",fillInt:0.25,fillCol:"#334466",rimInt:1.4,rimCol:"#eaf2ff",amb:0.16,exp:1.0,cel:2,spec:1.0,ao:0.85,shadow:0.45,line:0.8},
            "Horror Red": {keyAz:205,keyEl:-25,keyInt:1.9,keyCol:"#ff2211",fillInt:0.45,fillCol:"#aa1100",rimInt:1.2,rimCol:"#ff5533",amb:0.16,exp:1.0,cel:2,spec:1.0,ao:0.85,shadow:0.7,line:0.8},
            "Golden Hour": {keyAz:260,keyEl:22,keyInt:1.9,keyCol:"#ffc46b",fillInt:0.45,fillCol:"#ffe8d0",rimInt:1.3,rimCol:"#fff0b0",amb:0.25,exp:1.0,cel:0,spec:1.0,ao:0.85,shadow:0.45,line:0.8}
        };
        var relPreset = relPanel.add("dropdownlist", undefined,
            ["Studio Anime","Sunset","Neon Night","Moonlight","Horror Red","Golden Hour"]);
        relPreset.selection = 0;
        function relSlider(label, min, max, val) {
            var g = relPanel.add("group");
            g.add("statictext", undefined, label);
            var s = g.add("slider", undefined, val, min, max);
            s.preferredSize.width = 150;
            var t = g.add("edittext", undefined, String(val));
            t.characters = 6;
            s.onChanging = function () { t.text = String(Math.round(s.value * 100) / 100); };
            t.onChange = function () { var v = parseFloat(t.text); if (!isNaN(v)) s.value = v; };
            return s;
        }
        function relColor(label, val) {
            var g = relPanel.add("group");
            g.add("statictext", undefined, label);
            var t = g.add("edittext", undefined, val);
            t.characters = 9;
            return t;
        }
        var rKeyAz = relSlider("Key azimuth", 0, 360, 315);
        var rKeyEl = relSlider("Key elevation", -60, 90, 45);
        var rKeyInt = relSlider("Key intensity", 0, 3, 1.6);
        var rKeyCol = relColor("Key colour (hex)", "#ffd9a8");
        var rFillInt = relSlider("Fill intensity", 0, 3, 0.55);
        var rFillCol = relColor("Fill colour (hex)", "#a8c8ff");
        var rRimInt = relSlider("Rim intensity", 0, 3, 1.1);
        var rRimCol = relColor("Rim colour (hex)", "#ffffff");
        var rAmb = relSlider("Ambient", 0, 1, 0.22);
        var rExp = relSlider("Exposure", 0.2, 2.5, 1.0);
        var rCel = relSlider("Cel steps (0 smooth)", 0, 6, 3);
        var rSpec = relSlider("Specular (roughness/metallic)", 0, 3, 1.0);
        var rAo = relSlider("AO strength", 0, 1, 0.85);
        var rShadow = relSlider("Depth cast shadows", 0, 1, 0.45);
        var rLine = relSlider("Line-art preserve", 0, 1, 0.8);
        var rContrast = relSlider("Look: contrast", 0.5, 2, 1.0);
        var rGlow = relSlider("Look: glow", 0, 2, 0);
        var rStyle = relPanel.add("dropdownlist", undefined,
            ["anime", "realistic"]);
        rStyle.selection = 0;
        relPreset.onChange = function () {
            var p = REL_PRESETS[relPreset.selection.text];
            if (!p) return;
            rKeyAz.value = p.keyAz; rKeyEl.value = p.keyEl;
            rKeyInt.value = p.keyInt; rKeyCol.text = p.keyCol;
            rFillInt.value = p.fillInt; rFillCol.text = p.fillCol;
            rRimInt.value = p.rimInt; rRimCol.text = p.rimCol;
            rAmb.value = p.amb; rExp.value = p.exp; rCel.value = p.cel;
            rSpec.value = p.spec; rAo.value = p.ao;
            rShadow.value = p.shadow; rLine.value = p.line;
            status.text = "Relight preset: " + relPreset.selection.text;
        };
        function relightSettingsJSON() {
            function light(name, az, el, inten, col, wrap) {
                return '{"name":"' + name + '","enabled":' + (inten > 0) +
                    ',"azimuth":' + az + ',"elevation":' + el +
                    ',"distance":2.2,"radius":2.5,"color":"' + col +
                    '","intensity":' + inten + ',"wrap":' + wrap + '}';
            }
            return '{"lights":[' +
                light("key", rKeyAz.value, rKeyEl.value, rKeyInt.value, rKeyCol.text, 0.35) + ',' +
                light("fill", 45, 20, rFillInt.value, rFillCol.text, 0.6) + ',' +
                light("rim", 180, 35, rRimInt.value, rRimCol.text, 0.15) + ',' +
                light("back", 180, 10, 0, "#ff88cc", 0.5) +
                '],"ambient_intensity":' + rAmb.value +
                ',"exposure":' + rExp.value +
                ',"cel_steps":' + Math.round(rCel.value) +
                ',"specular_strength":' + rSpec.value +
                ',"ao_strength":' + rAo.value +
                ',"shadow_strength":' + rShadow.value +
                ',"lineart_preserve":' + rLine.value +
                ',"contrast":' + rContrast.value +
                ',"glow_strength":' + rGlow.value +
                ',"style":"' + rStyle.selection.text + '"}';
        }
        function writeRelightSettings(out) {
            var f = new File(out.fsName + "/relight_panel_settings.json");
            f.encoding = "UTF-8";
            f.open("w"); f.write(relightSettingsJSON()); f.close();
            return f;
        }
        function addRelightControls(comp) {
            var ctrl = comp.layers.addNull();
            ctrl.name = "AMVFX Relight Controls";
            ctrl.label = 9;
            function sliderCtl(name, val) {
                var fx = ctrl.property("ADBE Effect Parade").addProperty("ADBE Slider Control");
                fx.name = name;
                fx.property(1).setValue(val);
            }
            function colorCtl(name, hex) {
                var fx = ctrl.property("ADBE Effect Parade").addProperty("ADBE Color Control");
                fx.name = name;
                var h = hex.replace("#", "");
                fx.property(1).setValue([
                    parseInt(h.substring(0, 2), 16) / 255,
                    parseInt(h.substring(2, 4), 16) / 255,
                    parseInt(h.substring(4, 6), 16) / 255, 1]);
            }
            sliderCtl("Key Azimuth", rKeyAz.value);
            sliderCtl("Key Elevation", rKeyEl.value);
            sliderCtl("Key Intensity", rKeyInt.value);
            colorCtl("Key Colour", rKeyCol.text);
            sliderCtl("Fill Intensity", rFillInt.value);
            colorCtl("Fill Colour", rFillCol.text);
            sliderCtl("Rim Intensity", rRimInt.value);
            colorCtl("Rim Colour", rRimCol.text);
            sliderCtl("Ambient", rAmb.value);
            sliderCtl("Exposure", rExp.value);
            sliderCtl("Cel Steps", Math.round(rCel.value));
            sliderCtl("Specular", rSpec.value);
            sliderCtl("AO Strength", rAo.value);
            sliderCtl("Cast Shadows", rShadow.value);
            sliderCtl("Line-art Preserve", rLine.value);
            return ctrl;
        }
        var btnRelPreviews = relPanel.add("button", undefined,
            "Preview presets on my clip (grid comp)");
        btnRelPreviews.onClick = function () {
            var out = outFolder();
            if (!out.exists) { alert("Generate passes first."); return; }
            var run = q(pyCmd.text) + ' -m amvfx relight ' +
                      q(out.fsName) + ' --preset-previews';
            var cmd = isWin
                ? 'cmd /c "cd /d ' + q(amvfxDir.text) + ' && ' + run + '"'
                : 'cd ' + q(amvfxDir.text) + ' && ' + run;
            // callSystem returns no exit code: a failed run must
            // not import the PREVIOUS run's previews as success.
            var priorPreviews = new File(out.fsName +
                "/preset_previews/preset_previews.json");
            var priorPreviewStamp = priorPreviews.exists
                ? priorPreviews.modified.getTime() : 0;
            status.text = "Rendering preset previews on your clip...";
            pal.update();
            system.callSystem(cmd);
            var freshPreviews = new File(out.fsName +
                "/preset_previews/preset_previews.json");
            if (!freshPreviews.exists ||
                    freshPreviews.modified.getTime() <=
                        priorPreviewStamp) {
                status.text = "Preset previews failed - no new " +
                    "previews were written (old ones not imported).";
                alert("AMVFX preset previews failed: no new " +
                      "preset_previews.json in " + out.fsName +
                      ". Check the AMVFX folder / Python fields, " +
                      "then try again.");
                return;
            }
            var names = ["studio_anime","sunset","neon_night",
                         "moonlight","horror_red","golden_hour"];
            app.beginUndoGroup("AMVFX: preset previews");
            var items = [];
            for (var i = 0; i < names.length; i++) {
                var f = new File(out.fsName + "/preset_previews/" +
                                 names[i] + ".png");
                if (!f.exists) continue;
                var item = app.project.importFile(new ImportOptions(f));
                item.name = "AMVFX_preset_" + names[i];
                items.push(item);
            }
            if (items.length) {
                var w = items[0].width, h = items[0].height;
                var comp = app.project.items.addComp(
                    "AMVFX_Preset_Previews", w * 3, h * 2, 1, 1, 30);
                for (var j = 0; j < items.length; j++) {
                    var layer = comp.layers.add(items[j]);
                    layer.property("Position").setValue([
                        w * (j % 3) + w / 2,
                        h * Math.floor(j / 3) + h / 2]);
                }
                status.text = "Preset previews built from your clip: " +
                    comp.name + " (pick one, set it in the dropdown)";
            } else {
                status.text = "Preset previews failed - check output.";
            }
            app.endUndoGroup();
        };
        var btnRelBuild = relPanel.add("button", undefined,
            "3) Build Relight Comp (passes + controls)");
        var btnRelRender = relPanel.add("button", undefined,
            "4) Render Relight + Import (all passes)");
        btnRelBuild.onClick = function () {
            var out = outFolder();
            if (!out.exists) { alert("Generate passes first."); return; }
            writeRelightSettings(out);
            var comp = buildPassComp();
            if (comp instanceof CompItem) {
                app.beginUndoGroup("AMVFX: relight controls");
                comp.name = comp.name + "_Relight";
                for (var i = 1; i <= comp.numLayers; i++) {
                    var nm = comp.layer(i).name;
                    if (nm.indexOf("AMVFX_") === 0 && nm !== "AMVFX_source")
                        comp.layer(i).enabled = false; // passes = guides
                }
                addRelightControls(comp);
                app.endUndoGroup();
                status.text = "Relight comp built: " + comp.name +
                    " (pass layers hidden as guides, controls on null)";
            } else {
                status.text = "Relight comp not built - no pass " +
                    "comp could be created (see alert).";
            }
        };
        btnRelRender.onClick = function () {
            var out = outFolder();
            if (!out.exists) { alert("Generate passes first."); return; }
            var settingsFile = writeRelightSettings(out);
            var run = q(pyCmd.text) + ' -m amvfx relight ' + q(out.fsName) +
                      ' --settings ' + q(settingsFile.fsName);
            var cmd = isWin
                ? 'cmd /c "cd /d ' + q(amvfxDir.text) + ' && ' + run + '"'
                : 'cd ' + q(amvfxDir.text) + ' && ' + run;
            // Same freshness rule as Generate: relight_settings
            // .json is rewritten by every successful render, so a
            // failed run cannot pass off the old relit/ as new.
            var priorRelight = new File(out.fsName +
                "/relight_settings.json");
            var priorRelightStamp = priorRelight.exists
                ? priorRelight.modified.getTime() : 0;
            status.text = "Relighting with all passes... (AE is paused)";
            pal.update();
            system.callSystem(cmd);
            var freshRelight = new File(out.fsName +
                "/relight_settings.json");
            if (!freshRelight.exists ||
                    freshRelight.modified.getTime() <=
                        priorRelightStamp) {
                status.text = "Relight failed - no new render " +
                    "was written (previous relit output not " +
                    "imported).";
                alert("AMVFX relight failed: no new " +
                      "relight_settings.json in " + out.fsName +
                      ". Check the AMVFX folder / Python fields, " +
                      "then try again.");
                return;
            }
            /* Declared relight output is exclusive: sequence =
             * relit/ in the declared format, video = the declared
             * container only; a stale other-mode render never
             * substitutes. No record = legacy scan. */
            var record = amvfxReadJsonFile(out.fsName,
                                           "relight_settings.json");
            var rmode = String((record && record.output_mode) || "")
                .toLowerCase();
            var dir = new Folder(out.fsName + "/relit");
            var relitMovie = null, files = [], declaredName = "";
            if (record && rmode === "sequence") {
                declaredName = "relit/ (" +
                    amvfxSeqExt(record.image_format) + " sequence)";
                if (dir.exists)
                    files = dir.getFiles("*." +
                        amvfxSeqExt(record.image_format)) || [];
            } else if (record && rmode === "video") {
                var container = String(record.video_container || "")
                    .toLowerCase();
                declaredName = "relit." + (container || "?");
                if (" mp4 mov webm mkv ".indexOf(
                        " " + container + " ") !== -1) {
                    var cand = new File(out.fsName + "/relit." +
                                        container);
                    if (cand.exists) relitMovie = cand;
                }
            } else {
                var relitExts = ["/relit.mp4", "/relit.mov",
                                 "/relit.mkv", "/relit.webm"];
                for (var ri = 0; ri < relitExts.length; ri++) {
                    var legacy = new File(out.fsName + relitExts[ri]);
                    if (legacy.exists) { relitMovie = legacy; break; }
                }
                if (dir.exists) {
                    var seqPats = ["*.png", "*.jpg", "*.jpeg",
                                   "*.tif", "*.tiff"];
                    for (var pi = 0; pi < seqPats.length; pi++)
                        files = files.concat(
                            dir.getFiles(seqPats[pi]) || []);
                }
            }
            var onlyFiles = [];
            for (var fi = 0; fi < files.length; fi++)
                if (files[fi] instanceof File) onlyFiles.push(files[fi]);
            files = onlyFiles;
            files.sort(function (a, b) {
                return a.name < b.name ? -1 : 1; });
            if (!files.length && !relitMovie) {
                status.text = "Relight failed - no " +
                    (declaredName || "relit output") +
                    " was written.";
                return;
            }
            app.beginUndoGroup("AMVFX: import relit");
            var io = new ImportOptions(files.length ? files[0] : relitMovie);
            if (files.length > 1) io.sequence = true;
            var item = app.project.importFile(io);
            item.name = "AMVFX_relit";
            var comp = app.project.activeItem;
            if (comp instanceof CompItem) {
                var layer = comp.layers.add(item);
                layer.name = "AMVFX Relit (all passes)";
                layer.moveToBeginning();
                addRelightControls(comp);
            }
            app.endUndoGroup();
            status.text = "Relit imported (" +
                (files.length ? files.length + " frame(s)"
                              : relitMovie.name) +
                ", settings in relight_settings.json)";
        };

        pal.layout.resize();
        return pal;
    }

    // Frame range of a layer's in/out points, in source-frame indices
    // (end exclusive). inPoint/outPoint are composition time in seconds;
    // source time is (compTime - startTime) / stretch. Returns
    // {start: -1, end: -1} for the whole file when the range is
    // unmappable - still images, reversed layers (inPoint > outPoint),
    // or a zero stretch.
    function layerFrameRange(layer, comp, src) {
        // Source frames are counted at the SOURCE rate, not the comp
        // rate: a 24 fps clip trimmed in a 30 fps comp mapped to
        // 30 fps frame numbers, so Generate processed the wrong span
        // (25% too far into the file). FootageItem.frameRate is the
        // footage rate (AE scripting reference, AVItem); a rendered
        // precomp is written at the comp rate, so it keeps comp fps.
        var fps = comp.frameRate || 30;
        var durFrames = -1;
        if (src instanceof FootageItem) {
            if (src.frameRate > 0) fps = src.frameRate;
            if (src.duration > 0)
                durFrames = Math.ceil(src.duration * fps);
            else return {start: -1, end: -1, note: ""};  // still image
        }
        var stretch = (layer.stretch || 100) / 100;
        if (!stretch) return {start: -1, end: -1, note: ""};
        if (stretch < 0 || layer.inPoint > layer.outPoint)
            // Reversed layer: no forward frame range exists. Whole
            // file, but say so instead of silently widening the trim.
            return {start: -1, end: -1, note: "Layer is time-reversed, " +
                    "so the whole source file will be processed."};
        function toFrame(sec) {
            var f = Math.max(0, Math.round(sec * fps));
            return durFrames > 0 ? Math.min(f, durFrames) : f;
        }
        var start = toFrame((layer.inPoint - layer.startTime) / stretch);
        var end = toFrame((layer.outPoint - layer.startTime) / stretch);
        if (end <= start) return {start: -1, end: -1, note: ""};
        return {start: start, end: end, note: ""};
    }

    // Resolve the layer selected in the active comp's timeline to a
    // source file AMVFX can process. Footage -> its file on disk.
    // Composition -> rendered to a temp movie via the render queue
    // (the whole queue renders; H.264 template when available, else
    // Lossless). Anything else -> a plain-language error.
    // Returns {path, label, startFrame, endFrame}; the frame range is
    // the layer's in/out points mapped to source frames (-1/-1 = whole
    // file).
    function resolveSelectedClip() {
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem))
            return {error: "Open a composition and select a layer in " +
                           "the timeline first."};
        var sel = comp.selectedLayers;
        if (!sel || sel.length === 0)
            return {error: "No layer is selected in the active " +
                           "composition."};
        var layer = sel[0];
        var src = layer.source;
        var range = layerFrameRange(layer, comp, src);
        if (src instanceof FootageItem) {
            if (src.file)
                return {path: src.file.fsName,
                        label: layer.name + " (" + src.name + ")",
                        startFrame: range.start, endFrame: range.end,
                        note: range.note};
            return {error: "The selected layer's footage has no file " +
                           "on disk (generated or missing footage). " +
                           "Pick a file instead."};
        }
        if (src instanceof CompItem) {
            var safe = src.name.replace(/[^\w\- ]+/g, "_");
            var tmp = new File(Folder.temp.fsName +
                               "/AMVFX_selected_" + safe + ".mp4");
            var rqItem = null;
            try {
                rqItem = app.project.renderQueue.items.add(src);
                var om = rqItem.outputModules[1];
                try { om.applyTemplate("H.264"); }
                catch (e1) {
                    try { om.applyTemplate("Lossless"); } catch (e2) {}
                    tmp = new File(Folder.temp.fsName +
                                   "/AMVFX_selected_" + safe + ".mov");
                }
                om.file = tmp;
                app.project.renderQueue.render();
                rqItem.remove();
                if (tmp.exists)
                    return {path: tmp.fsName,
                            label: layer.name + " (rendered comp: " +
                                   src.name + ")",
                            startFrame: range.start, endFrame: range.end,
                            note: range.note};
                return {error: "Rendering the selected composition " +
                               "did not produce a file."};
            } catch (e) {
                try { if (rqItem) rqItem.remove(); } catch (e3) {}
                return {error: "Could not render the selected " +
                               "composition: " + e.toString()};
            }
        }
        return {error: "The selected layer is not footage or a " +
                       "composition - solids, text, shapes and cameras " +
                       "can't be a pass source. Select a video layer " +
                       "or a precomp."};
    }

    var panel = buildUI(thisObj);
    if (panel instanceof Window) {
        panel.center();
        panel.show();
    }
})(this);
