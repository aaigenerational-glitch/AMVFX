/*
 * AMVFX CEP extension — host (ExtendScript) side.
 *
 * The panel (client/main.js) runs the local engine itself via Node and
 * calls here only for After Effects work: file/folder pickers, the
 * selected timeline clip, and importing passes / building comps.
 * Every entry point takes ONE JSON string argument and returns
 * "OK:<payload>" or "ERROR:<actual reason>" — the old pipe-delimited
 * string building corrupted Windows paths (backslashes in a JS string
 * literal) and swallowed the real error (John, 2026-12-10).
 * ExtendScript has no JSON in older AE, so a tiny parser fallback is
 * included; stringify is hand-rolled for the small replies we send.
 */

function amvfxParse(json) {
    if (typeof JSON !== "undefined" && JSON.parse) return JSON.parse(json);
    return eval("(" + json + ")");  // trusted: our own panel's JSON
}
function amvfxEsc(s) {
    return String(s).replace(/\\/g, "\\\\").replace(/"/g, '\\"')
                    .replace(/\r/g, "\\r").replace(/\n/g, "\\n");
}
function amvfxErr(e, what) {
    return "ERROR:" + what + ": " + (e && e.toString ? e.toString() : e);
}

/* ---------- pickers (file explorer) ---------- */
function amvfxPickFile(json) {
    try {
        var f = File.openDialog("Choose a clip or image for AMVFX");
        return "OK:" + (f ? f.fsName : "");
    } catch (e) { return amvfxErr(e, "File picker failed"); }
}
function amvfxPickFolder(json) {
    try {
        var d = Folder.selectDialog("Choose the AMVFX passes folder");
        return "OK:" + (d ? d.fsName : "");
    } catch (e) { return amvfxErr(e, "Folder picker failed"); }
}

/* ---------- selected timeline clip ---------- */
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
function amvfxSelectedSourceJson(json) {
    try {
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem))
            return "ERROR:Open a composition and select a layer in the timeline first.";
        var sel = comp.selectedLayers;
        if (!sel || sel.length === 0)
            return "ERROR:No layer is selected in the active composition.";
        var layer = sel[0];
        var src = layer.source;
        var range = layerFrameRange(layer, comp, src);
        var path = null;
        if (src instanceof FootageItem) {
            if (!src.file)
                return "ERROR:The selected layer's footage has no file on disk (generated or missing footage). Pick a file instead.";
            path = src.file.fsName;
        } else if (src instanceof CompItem) {
            var safe = src.name.replace(/[^\w\- ]+/g, "_");
            var tmp = new File(Folder.temp.fsName + "/AMVFX_selected_" + safe + ".mp4");
            var rqItem = null;
            try {
                rqItem = app.project.renderQueue.items.add(src);
                var om = rqItem.outputModules[1];
                try { om.applyTemplate("H.264"); }
                catch (e1) {
                    try { om.applyTemplate("Lossless"); } catch (e2) {}
                    tmp = new File(Folder.temp.fsName + "/AMVFX_selected_" + safe + ".mov");
                }
                om.file = tmp;
                app.project.renderQueue.render();
                rqItem.remove();
                if (!tmp.exists)
                    return "ERROR:Rendering the selected composition did not produce a file.";
                path = tmp.fsName;
            } catch (e3) {
                try { if (rqItem) rqItem.remove(); } catch (e4) {}
                return amvfxErr(e3, "Could not render the selected composition");
            }
        } else {
            return "ERROR:The selected layer is not footage or a composition — solids, text, shapes and cameras can't be a pass source.";
        }
        return 'OK:{"path":"' + amvfxEsc(path) + '","start":' + range.start +
               ',"end":' + range.end + ',"note":"' +
               amvfxEsc(range.note || "") + '"}';
    } catch (e) { return amvfxErr(e, "Selected clip lookup failed"); }
}

/* ---------- import passes / build comps ---------- */
var AMVFX_PASSES = ["source", "alpha", "depth", "normal", "basecolor",
                    "roughness", "metallic", "specular", "ao"];

/* Output Module modes (v0.117+): a job is ONE of image sequence
 * (png/jpg/tif), per-pass video (mp4/mov/webm/mkv) or multi-layer
 * EXR. Import must read manifest.json and accept every mode — the
 * old PNG-or-.mp4 scan imported nothing from a ProRes .mov, VP9
 * .webm, JPEG/TIFF-sequence or EXR job. Filesystem scan stays as
 * the fallback for pre-manifest jobs. */
var AMVFX_SEQ_EXTS = ["png", "jpg", "jpeg", "tif", "tiff", "exr"];
var AMVFX_VID_EXTS = ["mp4", "mov", "webm", "mkv"];
function amvfxSortedFiles(dir, exts) {
    var out = [];
    for (var i = 0; i < exts.length; i++) {
        var files = dir.getFiles("*." + exts[i]) || [];
        for (var j = 0; j < files.length; j++)
            if (files[j] instanceof File) out.push(files[j]);
    }
    out.sort(function (a, b) {
        return a.name < b.name ? -1 : (a.name > b.name ? 1 : 0);
    });
    return out;
}
function amvfxSortedPngs(dir) { return amvfxSortedFiles(dir, ["png"]); }
function amvfxReadJsonFile(jobDir, name) {
    try {
        var f = new File(jobDir + "/" + name);
        if (!f.exists) return null;
        f.encoding = "UTF-8";
        if (!f.open("r")) return null;
        var text = f.read(); f.close();
        return amvfxParse(text);
    } catch (e) { return null; }
}
function amvfxReadManifest(jobDir) {
    return amvfxReadJsonFile(jobDir, "manifest.json");
}
/* Declared passes (manifest.passes) in panel order; [] = undeclared
 * (legacy job), where the filesystem scan decides. */
function amvfxDeclaredPasses(manifest) {
    var declared = (manifest && manifest.passes) || [], out = [];
    for (var i = 0; i < AMVFX_PASSES.length; i++)
        for (var j = 0; j < declared.length; j++)
            if (declared[j] === AMVFX_PASSES[i]) out.push(AMVFX_PASSES[i]);
    return out;
}
function amvfxSeqExt(imageFormat) {
    return {png: "png", jpeg: "jpg", jpg: "jpg",
            tiff: "tif", tif: "tif"}[
        String(imageFormat || "").toLowerCase()] || "png";
}
var AMVFX_LAST_MISSING = [];
function amvfxMissingSuffix() {
    return AMVFX_LAST_MISSING.length
        ? " (missing declared pass(es): " +
          AMVFX_LAST_MISSING.join(", ") + " — re-export the job)"
        : "";
}
function amvfxManifestFps(manifest) {
    /* Effective playback rate of a job: exports.fps (v0.185.0+),
     * else the request fingerprint's export_fps (pre-v0.185.0 jobs
     * recorded the SOURCE rate in manifest.fps while encoding pass
     * movies at the export rate), else manifest.fps. 0 = unknown. */
    if (!manifest) return 0;
    var exports_ = manifest.exports || {};
    var fps = parseFloat(exports_.fps);
    if (fps > 0) return fps;
    var request = manifest.request || {};
    fps = parseFloat(request.export_fps);
    if (fps > 0) return fps;
    fps = parseFloat(manifest.fps);
    return fps > 0 ? fps : 0;
}
function amvfxConformFps(item, manifest) {
    /* AE conforms image sequences to a default fps (often 30),
     * silently retiming a 24 fps job; the manifest rate is truth. */
    try {
        var fps = amvfxManifestFps(manifest);
        if (fps > 0 && item.mainSource)
            item.mainSource.conformFrameRate = fps;
    } catch (e) {}
}
function amvfxImportFile(f, seq, itemName, manifest) {
    var io = new ImportOptions(f);
    if (seq) io.sequence = true;
    var item = app.project.importFile(io);
    item.name = itemName;
    if (seq) amvfxConformFps(item, manifest);
    return item;
}
function amvfxImportPassItem(jobDir, name, manifest) {
    var exports_ = (manifest && manifest.exports) || {};
    var mode = String(exports_.output_mode || "").toLowerCase();
    var i, f, dir, files;
    /* Manifest-declared mode is EXCLUSIVE (mirrors host_layout.py):
     * a sequence job never substitutes a stale per-pass movie or
     * frames of another format, a video job never substitutes a
     * stale sequence/container, and an EXR job's passes live as
     * layers in exr/. Filesystem fallback is legacy/no-manifest
     * only — stale output from an earlier export in another mode
     * must not pass itself off as this job. */
    if (manifest && mode === "exr") return null;
    if (manifest && mode === "video") {
        var declared = exports_.video_files || [];
        for (i = 0; i < declared.length; i++) {
            var fn = String(declared[i]);
            /* Declared names only: a crafted manifest must not
             * point the import outside the job folder. */
            if (fn.indexOf("/") !== -1 || fn.indexOf("\\") !== -1)
                continue;
            if (fn.indexOf(name + ".") === 0 &&
                    (" " + AMVFX_VID_EXTS.join(" ") + " ").indexOf(
                        " " + fn.slice(name.length + 1).toLowerCase() + " ") !== -1) {
                f = new File(jobDir + "/" + fn);
                if (f.exists)
                    return amvfxImportFile(f, false,
                                           "AMVFX_" + name, manifest);
            }
        }
        return null;
    }
    if (manifest && mode === "sequence") {
        dir = new Folder(jobDir + "/" + name);
        if (!dir.exists) return null;
        files = amvfxSortedFiles(dir, [amvfxSeqExt(exports_.image_format)]);
        return files.length
            ? amvfxImportFile(files[0], files.length > 1,
                              "AMVFX_" + name, manifest)
            : null;
    }
    /* Legacy / pre-manifest job: scan what is on disk. */
    dir = new Folder(jobDir + "/" + name);
    if (dir.exists) {
        files = amvfxSortedFiles(dir, AMVFX_SEQ_EXTS);
        if (files.length)
            return amvfxImportFile(files[0], files.length > 1,
                                   "AMVFX_" + name, manifest);
    }
    for (i = 0; i < AMVFX_VID_EXTS.length; i++) {
        f = new File(jobDir + "/" + name + "." + AMVFX_VID_EXTS[i]);
        if (f.exists)
            return amvfxImportFile(f, false, "AMVFX_" + name, manifest);
    }
    return null;
}
function amvfxCompNameFromJob(jobDir) {
    var base = String(jobDir || "").replace(/[\\\/]+$/, "")
        .split(/[\\\/]/).pop().replace(/_amvfx$/i, "")
        .replace(/[^\w\- ]+/g, "_").replace(/^\s+|\s+$/g, "");
    return "AMVFX_" + (base || "passes");
}
/* Import every pass in jobDir and build a comp. Returns the comp. */
function amvfxBuildPassComp(jobDir, compSuffix) {
    var folder = new Folder(jobDir);
    if (!folder.exists)
        throw new Error("Passes folder does not exist: " + jobDir);
    var manifest = amvfxReadManifest(jobDir);
    var exports_ = (manifest && manifest.exports) || {};
    var mode = String(exports_.output_mode || "").toLowerCase();
    var declared = amvfxDeclaredPasses(manifest);
    var wanted = declared.length ? declared : AMVFX_PASSES;
    var items = [], first = null, missing = [];
    AMVFX_LAST_MISSING = [];
    for (var i = 0; i < wanted.length; i++) {
        var item = null;
        try { item = amvfxImportPassItem(jobDir, wanted[i], manifest); }
        catch (e) {
            throw new Error("Importing pass '" + wanted[i] +
                            "' failed: " + e.toString());
        }
        if (item) { items.push(item); if (!first) first = item; }
        else if (declared.length && mode !== "exr")
            missing.push(wanted[i]);
    }
    /* EXR primary/companion: import the multi-layer sequence too —
     * an EXR-mode job has no per-pass folders at all. */
    var wantExr = !manifest || mode === "exr" ||
        exports_.exr_companion || exports_.multilayer_exr;
    var exrDir = new Folder(jobDir + "/exr");
    if (wantExr && exrDir.exists) {
        var exrs = amvfxSortedFiles(exrDir, ["exr"]);
        if (exrs.length) {
            var exrItem = amvfxImportFile(exrs[0], exrs.length > 1,
                                          "AMVFX_multilayer_EXR", manifest);
            items.push(exrItem);
            if (!first) first = exrItem;
        } else if (mode === "exr") {
            missing = declared.length ? declared : ["exr"];
        } else if (exports_.exr_companion || exports_.multilayer_exr) {
            missing.push("exr");
        }
    } else if (mode === "exr") {
        missing = declared.length ? declared : ["exr"];
    }
    AMVFX_LAST_MISSING = missing;
    if (!first)
        throw new Error("No pass files found in " + jobDir +
            (missing.length
                ? " (declared in the manifest but missing on disk: " +
                  missing.join(", ") + ")"
                : " (looked for source/ alpha/ depth/ … image " +
                  "sequences, per-pass movies .mp4/.mov/.webm/.mkv " +
                  "and exr/)") +
            ". Generate passes first.");
    var fps = amvfxManifestFps(manifest) || (first.frameRate || 30);
    var duration = Math.max(first.duration || 0, 0);
    if (manifest && manifest.frames > 0)
        duration = Math.max(duration, manifest.frames / fps);
    var comp = app.project.items.addComp(
        amvfxCompNameFromJob(jobDir) + (compSuffix || ""),
        first.width || 1920, first.height || 1080,
        first.pixelAspect || 1, Math.max(duration, 1 / fps), fps);
    for (var j = items.length - 1; j >= 0; j--) comp.layers.add(items[j]);
    comp.openInViewer();
    return comp;
}
function amvfxRelightControls(comp, settings) {
    settings = settings || {};
    var lights = settings.lights || [];
    var key = null;
    for (var i = 0; i < lights.length; i++)
        if (lights[i].name === "key") key = lights[i];
    key = key || lights[0] || {};
    var ctrl = comp.layers.addNull();
    ctrl.name = "AMVFX Relight Controls";
    ctrl.label = 9;
    function sliderCtl(name, val) {
        var fx = ctrl.property("ADBE Effect Parade")
                     .addProperty("ADBE Slider Control");
        fx.name = name;
        fx.property(1).setValue(parseFloat(val) || 0);
    }
    function colorCtl(name, hex) {
        var fx = ctrl.property("ADBE Effect Parade")
                     .addProperty("ADBE Color Control");
        fx.name = name;
        var h = String(hex || "#ffffff").replace("#", "");
        fx.property(1).setValue([
            parseInt(h.substring(0, 2), 16) / 255,
            parseInt(h.substring(2, 4), 16) / 255,
            parseInt(h.substring(4, 6), 16) / 255, 1]);
    }
    sliderCtl("Key Azimuth", key.azimuth);
    sliderCtl("Key Elevation", key.elevation);
    sliderCtl("Key Intensity", key.intensity);
    colorCtl("Key Colour", key.color);
    sliderCtl("Cel Steps", settings.cel_steps);
    sliderCtl("Exposure", settings.exposure);
    sliderCtl("Specular", settings.specular_strength);
    sliderCtl("Cast Shadows", settings.shadow_strength);
    sliderCtl("Rays / Glow", settings.glow_strength);
    return ctrl;
}
function amvfxImportFolderJson(json) {
    try {
        var arg = amvfxParse(json);
        app.beginUndoGroup("AMVFX: import passes");
        try {
            var comp = amvfxBuildPassComp(arg.jobDir, "");
            app.endUndoGroup();
            return "OK:" + comp.name + amvfxMissingSuffix();
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Import passes failed"); }
}
function amvfxImportRelightJson(json) {
    try {
        var arg = amvfxParse(json);
        app.beginUndoGroup("AMVFX: relight comp");
        try {
            var comp = amvfxBuildPassComp(arg.jobDir, "_Relight");
            for (var i = 1; i <= comp.numLayers; i++) {
                var nm = comp.layer(i).name;
                if (nm.indexOf("AMVFX_") === 0 && nm !== "AMVFX_source")
                    comp.layer(i).enabled = false;  // hidden pass guides
            }
            amvfxRelightControls(comp, arg.settings);
            app.endUndoGroup();
            return "OK:" + comp.name + amvfxMissingSuffix();
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Build relight comp failed"); }
}
function amvfxImportRelitJson(json) {
    try {
        var arg = amvfxParse(json);
        /* Relight output follows relight_settings.json when it
         * declares a mode: sequence = relit/ in the declared
         * format only, video = relit.<declared container> only.
         * A stale relit/ sequence must not substitute for the
         * declared movie (or vice versa). No record = legacy scan. */
        var record = amvfxReadJsonFile(arg.jobDir,
                                       "relight_settings.json");
        var rmode = String((record && record.output_mode) || "")
            .toLowerCase();
        var dir = new Folder(arg.jobDir + "/relit");
        var files = [], movie = null, declaredName = "";
        if (record && rmode === "sequence") {
            declaredName = "relit/ (" +
                amvfxSeqExt(record.image_format) + " sequence)";
            files = dir.exists ? amvfxSortedFiles(
                dir, [amvfxSeqExt(record.image_format)]) : [];
        } else if (record && rmode === "video") {
            var container = String(record.video_container || "")
                .toLowerCase();
            declaredName = "relit." + (container || "?");
            if ((" " + AMVFX_VID_EXTS.join(" ") + " ").indexOf(
                    " " + container + " ") !== -1) {
                var cand = new File(arg.jobDir + "/relit." + container);
                if (cand.exists) movie = cand;
            }
        } else {
            files = dir.exists
                ? amvfxSortedFiles(dir, AMVFX_SEQ_EXTS) : [];
            var relitExts = ["/relit.mp4", "/relit.mov", "/relit.mkv",
                             "/relit.webm"];
            for (var ri = 0; ri < relitExts.length; ri++) {
                var legacy = new File(arg.jobDir + relitExts[ri]);
                if (legacy.exists) { movie = legacy; break; }
            }
        }
        if (!files.length && !movie)
            return "ERROR:No " + (declaredName ||
                   "relit/ sequence or relit.mp4/.mov/.mkv/.webm") +
                   " in " + arg.jobDir +
                   " — render the relight first.";
        app.beginUndoGroup("AMVFX: import relit");
        try {
            var fpsRecord = record && record.fps
                ? {fps: record.fps} : amvfxReadManifest(arg.jobDir);
            var item = files.length
                ? amvfxImportFile(files[0], files.length > 1,
                                  "AMVFX_relit", fpsRecord)
                : amvfxImportFile(movie, false, "AMVFX_relit", null);
            var comp = app.project.activeItem;
            if (!(comp instanceof CompItem))
                comp = amvfxBuildPassComp(arg.jobDir, "_Relight");
            var layer = comp.layers.add(item);
            layer.name = "AMVFX Relit (all passes)";
            layer.moveToBeginning();
            amvfxRelightControls(comp, arg.settings);
            comp.openInViewer();
            app.endUndoGroup();
            return "OK:" + comp.name;
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Import relit failed"); }
}

/* ---------- character stage (WIP) ---------- */
/* Import the staged composite PNG the panel rendered with the engine
 * (amvfx stage) and put it on top of the active comp, creating a comp
 * at the footage size when none is open. */
function amvfxImportStagedJson(json) {
    try {
        var arg = amvfxParse(json);
        var file = new File(String(arg.path || ""));
        if (!file.exists)
            return "ERROR:Staged composite not found at " + file.fsName +
                   " — run Stage Character again.";
        app.beginUndoGroup("AMVFX: character stage");
        try {
            var item = app.project.importFile(new ImportOptions(file));
            item.name = "AMVFX_staged";
            var comp = app.project.activeItem;
            if (!(comp instanceof CompItem))
                comp = app.project.items.addComp(
                    "AMVFX Character Stage", item.width, item.height,
                    item.pixelAspect || 1, 10, 30);
            var layer = comp.layers.add(item);
            layer.name = "AMVFX Staged Character";
            layer.moveToBeginning();
            comp.openInViewer();
            app.endUndoGroup();
            return "OK:Staged character imported into comp \u201c" +
                   comp.name + "\u201d.";
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Import staged character failed"); }
}

/* ---------- third-party plugin detection / presets (WIP) ---------- */
/* app.effects is the official installed-effects list (AE Scripting
 * Guide, Application object). The panel hands it to the engine
 * (amvfx plugins) which matches Optical Flares / Saber / Deep Glow /
 * Magic Bullet Looks / Red Giant / Sapphire / BCC and says which
 * extra presets they unlock. Applying a preset adds the real
 * AE-reported effect (by matchName) to the selected layer; AMVFX
 * never bundles third-party code/assets and never guesses plugin
 * parameter indices (they differ per version) — tune in AE. */
function amvfxProbeEffectsJson(json) {
    try {
        var out = [];
        for (var i = 0; i < app.effects.length; i++) {
            var e = app.effects[i];
            out.push('{"displayName":"' + amvfxEsc(e.displayName || "") +
                     '","category":"' + amvfxEsc(e.category || "") +
                     '","matchName":"' + amvfxEsc(e.matchName || "") +
                     '","version":"' + amvfxEsc(e.version || "") + '"}');
        }
        return "OK:[" + out.join(",") + "]";
    } catch (e) { return amvfxErr(e, "Plugin probe failed"); }
}
function amvfxApplyEffectJson(json) {
    try {
        var arg = amvfxParse(json);
        // Effect stack: steps[] (primary + companions) when the
        // panel sent them, else the single legacy matchName.
        var steps = (arg.steps && arg.steps.length) ? arg.steps
            : [{ matchName: String(arg.matchName || ""),
                 pluginName: String(arg.pluginName || "the plugin") }];
        if (!steps[0].matchName)
            return "ERROR:No effect matchName given — run Detect plugins first.";
        var found = [];
        for (var s = 0; s < steps.length; s++) {
            var hit = null;
            for (var i = 0; i < app.effects.length; i++)
                if (app.effects[i].matchName === steps[s].matchName)
                    { hit = app.effects[i]; break; }
            if (!hit)
                return "ERROR:Effect " + steps[s].matchName +
                       " is not installed in this After Effects — " +
                       "install " +
                       String(steps[s].pluginName || "the plugin") +
                       " first, then Detect plugins again. " +
                       "Nothing was applied.";
            found.push(hit);
        }
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem) || comp.numLayers === 0)
            return "ERROR:Open a composition with a layer first, then apply.";
        var sel = comp.selectedLayers;
        var layer = (sel && sel.length) ? sel[0] : comp.layer(1);
        app.beginUndoGroup("AMVFX: " +
            String(arg.presetName || found[0].displayName));
        try {
            for (var a = 0; a < found.length; a++)
                layer.property("ADBE Effect Parade")
                     .addProperty(found[a].matchName);
            app.endUndoGroup();
        } catch (e2) { app.endUndoGroup(); throw e2; }
        var names = [];
        for (var n = 0; n < found.length; n++)
            names.push(found[n].displayName);
        return "OK:" + names.join(" + ") + " added to layer " +
               layer.name + " — tune in Effect Controls.";
    } catch (e) { return amvfxErr(e, "Apply plugin preset failed"); }
}

/* ---------- legacy entry points (old panel / ScriptUI parity) ------
 * Kept working, with tilde expansion and real error returns. Engine
 * runs here discard output, so the CEP panel no longer uses these. */
function q(p) { return '"' + String(p).replace(/"/g, "") + '"'; }
function amvfxExpand(p) {
    p = String(p || "");
    if (p === "~" || p.indexOf("~/") === 0)
        return Folder("~").fsName + p.slice(1);
    return p;
}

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
function amvfxOutFolder(srcPath) {
    var src = new File(srcPath);
    var name = src.name;  // ExtendScript File.name is URI-encoded
    try { name = decodeURI(name); } catch (e) {}
    var base = name.replace(/\.[^\.]+$/, "");
    return new Folder(src.parent.fsName + "/" + amvfxSafeJobName(base));
}
function amvfxRunEngine(amvfxDir, py, run) {
    var isWin = ($.os.indexOf("Windows") !== -1);
    var cmd = isWin
        ? 'cmd /c "cd /d ' + q(amvfxExpand(amvfxDir)) + " && " + run + '"'
        : "cd " + q(amvfxExpand(amvfxDir)) + " && " + run;
    return system.callSystem(cmd);
}
function amvfxGenerate(args) {
    try {
        var p = args.split("|");
        var out = amvfxOutFolder(p[2]);
        var run = q(p[1]) + " -m amvfx " + q(p[2]) + " --out " +
                  q(out.fsName) + " --profile " + p[3] +
                  " --passes " + p[4];
        var s = parseInt(p[5], 10), e = parseInt(p[6], 10);
        if (!isNaN(s) && s >= 0 && !isNaN(e))
            run += " --start-frame " + s + " --end-frame " + e;
        amvfxRunEngine(p[0], p[1], run);
        return new File(out.fsName + "/manifest.json").exists
            ? "OK:" + out.fsName
            : "ERROR:Generation produced no manifest in " + out.fsName +
              " — check the AMVFX install folder and Python path.";
    } catch (e) { return amvfxErr(e, "Generate failed"); }
}
function amvfxImport(args) {
    try {
        var out = amvfxOutFolder(args);
        app.beginUndoGroup("AMVFX: import passes");
        try {
            var comp = amvfxBuildPassComp(out.fsName, "");
            app.endUndoGroup();
            return "OK:" + comp.name;
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Import failed"); }
}
function amvfxSelectedSource() {
    var res = amvfxSelectedSourceJson("{}");
    if (res.indexOf("OK:") !== 0) return res;
    var info = amvfxParse(res.slice(3));
    return "OK:" + info.path + "|" + info.start + "|" + info.end;
}
