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
function layerFrameRange(layer, comp) {
    var fps = comp.frameRate || 30;
    var stretch = (layer.stretch || 100) / 100;
    if (!stretch) return {start: -1, end: -1};
    function toFrame(sec) { return Math.max(0, Math.round(sec * fps)); }
    var start = toFrame((layer.inPoint - layer.startTime) / stretch);
    var end = toFrame((layer.outPoint - layer.startTime) / stretch);
    if (end <= start) return {start: -1, end: -1};
    return {start: start, end: end};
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
        var range = layerFrameRange(layer, comp);
        var src = layer.source;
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
               ',"end":' + range.end + "}";
    } catch (e) { return amvfxErr(e, "Selected clip lookup failed"); }
}

/* ---------- import passes / build comps ---------- */
var AMVFX_PASSES = ["source", "alpha", "depth", "normal", "basecolor",
                    "roughness", "metallic", "specular", "ao"];

function amvfxSortedPngs(dir) {
    var files = dir.getFiles("*.png") || [];
    files.sort(function (a, b) {
        return a.name < b.name ? -1 : (a.name > b.name ? 1 : 0);
    });
    return files;
}
function amvfxImportPassItem(jobDir, name) {
    var dir = new Folder(jobDir + "/" + name);
    var f = null, seq = false;
    if (dir.exists) {
        var files = amvfxSortedPngs(dir);
        if (files.length) { f = files[0]; seq = files.length > 1; }
    }
    if (!f) {
        var mp4 = new File(jobDir + "/" + name + ".mp4");
        if (mp4.exists) f = mp4;
    }
    if (!f) return null;
    var io = new ImportOptions(f);
    if (seq) io.sequence = true;
    var item = app.project.importFile(io);
    item.name = "AMVFX_" + name;
    return item;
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
    var items = [], first = null, missing = [];
    for (var i = 0; i < AMVFX_PASSES.length; i++) {
        var item = null;
        try { item = amvfxImportPassItem(jobDir, AMVFX_PASSES[i]); }
        catch (e) {
            throw new Error("Importing pass '" + AMVFX_PASSES[i] +
                            "' failed: " + e.toString());
        }
        if (item) { items.push(item); if (!first) first = item; }
        else missing.push(AMVFX_PASSES[i]);
    }
    if (!first)
        throw new Error("No pass files found in " + jobDir +
            " (looked for source/ alpha/ depth/ … PNG sequences and " +
            "per-pass .mp4 files). Generate passes first.");
    var comp = app.project.items.addComp(
        amvfxCompNameFromJob(jobDir) + (compSuffix || ""),
        first.width || 1920, first.height || 1080,
        first.pixelAspect || 1, Math.max(first.duration || 0, 1),
        first.frameRate || 30);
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
            return "OK:" + comp.name;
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
            return "OK:" + comp.name;
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Build relight comp failed"); }
}
function amvfxImportRelitJson(json) {
    try {
        var arg = amvfxParse(json);
        var dir = new Folder(arg.jobDir + "/relit");
        if (!dir.exists)
            return "ERROR:No relit/ folder in " + arg.jobDir +
                   " — render the relight first.";
        var files = amvfxSortedPngs(dir);
        if (!files.length) return "ERROR:relit/ contains no frames.";
        app.beginUndoGroup("AMVFX: import relit");
        try {
            var io = new ImportOptions(files[0]);
            if (files.length > 1) io.sequence = true;
            var item = app.project.importFile(io);
            item.name = "AMVFX_relit";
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
function amvfxOutFolder(srcPath) {
    var src = new File(srcPath);
    var base = src.name.replace(/\.[^\.]+$/, "");
    return new Folder(src.parent.fsName + "/" + base + "_amvfx");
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
