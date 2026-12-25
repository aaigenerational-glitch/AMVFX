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
function amvfxPickFiles(json) {
    /* Multi-select for the Generate batch queue. Returns
     * OK:<JSON array of fsName strings> ([] = cancelled). */
    try {
        var files = File.openDialog(
            "Choose clips or images for the AMVFX batch queue",
            undefined, true);
        if (!files) return "OK:[]";
        if (!(files instanceof Array)) files = [files];
        var names = [];
        for (var i = 0; i < files.length; i++)
            names.push('"' + amvfxEsc(files[i].fsName) + '"');
        return "OK:[" + names.join(",") + "]";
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
/* ---------- render-queue safety (host audit #2/#3) ----------
 * renderQueue.render() renders EVERY queued item, so resolving a
 * selected precomp used to render the user's whole queue (hours,
 * overwriting their outputs) and a fixed temp name that was never
 * deleted meant a failed render returned the PREVIOUS comp's movie
 * as this one. Snapshot + unqueue the other items first, restore
 * them afterwards on every path, render to a unique temp file
 * (deleted first if it somehow exists), and only accept a fresh,
 * non-empty movie from a DONE item. */
function amvfxJoinNotes(parts) {
    var out = [];
    for (var i = 0; i < parts.length; i++)
        if (parts[i]) out.push(parts[i]);
    return out.join(" ");
}
function amvfxLayerEffectWarning(layer, subject) {
    try {
        var fx = layer.property("ADBE Effect Parade");
        if (fx && fx.numProperties > 0)
            return subject + " has " + fx.numProperties +
                " effect(s) — effects/masks/transform/opacity/" +
                "blending on that layer itself are not included; " +
                "passes come from the source file/precomp itself.";
    } catch (e) {}
    return "";
}
function amvfxSelectedWarnings(sel, layer) {
    var warnings = [];
    if (sel && sel.length > 1)
        warnings.push(sel.length + " layers are selected; only the " +
            "first (\"" + layer.name + "\") is used as the source.");
    var fxWarning = amvfxLayerEffectWarning(
        layer, "The selected layer");
    if (fxWarning) warnings.push(fxWarning);
    return warnings;
}
function amvfxDisableOtherQueueItems() {
    var rq = app.project.renderQueue;
    if (rq.rendering)
        throw new Error("The render queue is already rendering — " +
            "wait for it to finish (or stop it), then try again. " +
            "Nothing was changed.");
    var queued = [], i, item;
    for (i = 1; i <= rq.numItems; i++) {
        item = rq.item(i);
        if (item && item.render) queued.push(item);
    }
    var disabled = [];
    try {
        for (i = 0; i < queued.length; i++) {
            queued[i].render = false;  // status -> UNQUEUED
            disabled.push(queued[i]);
        }
    } catch (e) {
        amvfxRestoreQueueItems(disabled);
        throw e;
    }
    return disabled;
}
function amvfxRestoreQueueItems(disabled) {
    var failures = 0;
    for (var i = 0; i < (disabled || []).length; i++) {
        try { disabled[i].render = true; }  // status -> QUEUED
        catch (e) { failures++; }
    }
    return failures;
}
/* AMVFX-RENDER-CORE-BEGIN */
/* Precomp temp-render core (v0.312.0), shared verbatim (modulo
 * indentation) by the CEP host and the ScriptUI panel -- parity
 * is test-asserted, edit both or neither.
 *
 * Root cause of "did not produce a fresh movie file": the old
 * code applyTemplate("H.264"), but no stock template has that
 * name (stock is "H.264 - Match Render Settings - 15 Mbps" with
 * en dashes), the throw was swallowed, the Lossless fallback on
 * Windows writes AVI, the temp name was guessed .mov, om.file
 * was never read back, and the freshness gate checked the
 * guessed path -- so a perfectly good .avi was rejected and
 * orphaned. Now: enumerate om.templates and pick a real name,
 * re-fetch the output module after applyTemplate (applying a
 * template can invalidate the old reference), derive the
 * extension from the module's actual Format setting, read
 * om.file back as the actual path, and accept a fresh non-empty
 * actual file whatever its extension. Every failure names the
 * templates tried/applied, the output module, its Format, the
 * expected vs actual path, the queue status and every caught
 * error, so a host error code is attributable instead of
 * swallowed. */
function amvfxRenderErrText(e) {
    return String(e && e.toString ? e.toString() : e);
}
function amvfxOutputTemplateCandidates(templates) {
    var patterns = [
        /^H\.264.*15\s*Mbps/i,
        /^H\.264.*40\s*Mbps/i,
        /^H\.264.*[^0-9]5\s*Mbps/i,
        /^H\.264$/i,
        /^H\.264(\s|[-\u2013\u2014]|$)/i,
        /^Lossless with Alpha/i,
        /^Lossless$/i,
        /^Lossless\b/i
    ];
    var out = [], i, j, name;
    for (i = 0; i < patterns.length; i++) {
        for (j = 0; j < templates.length; j++) {
            name = String(templates[j]);
            if (patterns[i].test(name) &&
                    ("|" + out.join("|") + "|").indexOf(
                        "|" + name + "|") < 0) {
                out.push(name);
                break;
            }
        }
    }
    if (!templates.length) {
        /* Enumeration unavailable/empty: try the documented
         * stock names (en dash = \u2013) rather than the old
         * nonexistent bare "H.264". */
        out = ["H.264 \u2013 Match Render Settings \u2013 15 Mbps",
               "H.264 \u2013 Match Render Settings \u2013 40 Mbps",
               "H.264 \u2013 Match Render Settings \u2013 5 Mbps",
               "Lossless with Alpha", "Lossless"];
    }
    out.push(null);  // default output-module settings, last resort
    return out;
}
function amvfxFormatExt(format) {
    var f = String(format || "");
    if (/h\.?264/i.test(f)) return ".mp4";
    if (/quicktime/i.test(f)) return ".mov";
    if (/video for windows|\bavi\b/i.test(f)) return ".avi";
    if (/mpeg-?4|\bmp4\b/i.test(f)) return ".mp4";
    if (/windows media|\bwmv\b/i.test(f)) return ".wmv";
    return "";
}
function amvfxReadOutputFormat(om, diag) {
    try {
        if (!om || typeof om.getSettings !== "function") {
            diag.errors.push("getSettings unavailable on the " +
                             "output module");
            return "";
        }
        var fmt = (typeof GetSettingsFormat !== "undefined" &&
                   GetSettingsFormat.STRING !== undefined)
            ? GetSettingsFormat.STRING : "STRING";
        var settings = om.getSettings(fmt);
        if (!settings) return "";
        var value = settings.Format;
        if (value === undefined) value = settings.format;
        return value === undefined || value === null
            ? "" : String(value);
    } catch (e) {
        diag.errors.push("getSettings(STRING): " +
                         amvfxRenderErrText(e));
        return "";
    }
}
function amvfxUniqueTempStem(safe) {
    var stem = String(safe || "comp").slice(0, 60);
    var stamp = new Date().getTime();
    var exts = [".mp4", ".mov", ".avi"];
    for (var attempt = 0; attempt < 100; attempt++) {
        var base = Folder.temp.fsName + "/AMVFX_selected_" + stem +
            "_" + stamp + "_" +
            Math.floor(Math.random() * 1000000000) + "_" + attempt;
        /* Pre-delete every sibling of this unique stem: a stale
         * .avi/.mov/.mp4 from an earlier run must never pass
         * the freshness gate, and a sibling we cannot delete
         * means this stem is not safely ours -- try another. */
        var clear = true;
        for (var i = 0; i < exts.length; i++) {
            var f = new File(base + exts[i]);
            try { if (f.exists) f.remove(); } catch (e) {}
            if (f.exists) clear = false;
        }
        if (clear) return base;
    }
    throw new Error("Could not find a free temp file name in " +
                    Folder.temp.fsName);
}
function amvfxRemoveRenderFiles(stem, extraPaths) {
    var paths = [], i, p;
    if (stem) {
        paths.push(stem + ".mp4");
        paths.push(stem + ".mov");
        paths.push(stem + ".avi");
    }
    for (i = 0; i < (extraPaths || []).length; i++)
        if (extraPaths[i]) paths.push(extraPaths[i]);
    var failures = [];
    for (i = 0; i < paths.length; i++) {
        p = paths[i];
        var seen = false;
        for (var j = 0; j < i; j++)
            if (paths[j] === p) seen = true;
        if (seen) continue;
        try {
            var f = new File(p);
            if (f.exists) f.remove();
            if (f.exists) failures.push(p);
        } catch (e) { failures.push(p); }
    }
    return failures;
}
function amvfxRenderDiagnostics(diag) {
    var tried = [];
    for (var i = 0; i < diag.tried.length; i++)
        tried.push(diag.tried[i] === null
            ? "(default output module settings)"
            : '"' + diag.tried[i] + '"');
    return "Diagnostics: template tried=" +
        (tried.length ? tried.join(", ") : "(none)") +
        "; template applied=" +
        (diag.applied ? '"' + diag.applied + '"' : "(none)") +
        "; output module=" +
        (diag.omName ? '"' + diag.omName + '"' : "(unknown)") +
        "; Format=" +
        (diag.format ? '"' + diag.format + '"' : "(not reported)") +
        "; expected=" + (diag.expected || "(none)") +
        "; actual=" + (diag.actual || "(none)") +
        "; queue status=" +
        (diag.status === null || diag.status === undefined ||
         diag.status === "" ? "(unknown)" : diag.status) +
        "; errors=" +
        (diag.errors.length ? diag.errors.join(" | ") : "(none)") +
        ".";
}
function amvfxQueueStatusText(status) {
    if (status === null || status === undefined) return "";
    try {
        if (typeof RQItemStatus !== "undefined") {
            var names = ["DONE", "FAILED", "QUEUED", "UNQUEUED",
                         "RENDERING", "USER_STOPPED"];
            for (var i = 0; i < names.length; i++)
                if (RQItemStatus[names[i]] !== undefined &&
                        status === RQItemStatus[names[i]])
                    return names[i] + " (" + status + ")";
        }
    } catch (e) {}
    return String(status);
}
function amvfxRenderCompCore(src, safe, subject) {
    var diag = {tried: [], applied: "", omName: "", format: "",
                expected: "", actual: "", status: "", errors: []};
    var disabled = [], rqItem = null, stem = null;
    var renderStarted = 0, rqStatus = null, renderError = null;
    try {
        /* Unqueue the user's items BEFORE adding ours, so
         * render() renders only this precomp. */
        disabled = amvfxDisableOtherQueueItems();
        rqItem = app.project.renderQueue.items.add(src);
        var om = rqItem.outputModules[1];
        if (!om)
            throw new Error("The render queue item has no " +
                            "output module.");
        var templates = [];
        try {
            var listed = om.templates;
            if (listed)
                for (var ti = 0; ti < listed.length; ti++)
                    templates.push(String(listed[ti]));
        } catch (e0) {
            diag.errors.push("listing output module templates: " +
                             amvfxRenderErrText(e0));
        }
        var candidates = amvfxOutputTemplateCandidates(templates);
        for (var ci = 0; ci < candidates.length; ci++) {
            var candidate = candidates[ci];
            diag.tried.push(candidate);
            if (candidate === null) {
                diag.applied = "default";
                break;
            }
            try {
                om.applyTemplate(candidate);
                diag.applied = candidate;
                break;
            } catch (e1) {
                diag.errors.push('applyTemplate "' + candidate +
                                 '": ' + amvfxRenderErrText(e1));
            }
        }
        /* applyTemplate can invalidate the output-module
         * reference; always re-fetch before reading settings
         * or setting the file. */
        try {
            var refetched = rqItem.outputModules[1];
            if (refetched) om = refetched;
        } catch (e2) {
            diag.errors.push("re-fetching output module after " +
                             "applyTemplate: " +
                             amvfxRenderErrText(e2));
        }
        try { diag.omName = String(om.name || ""); }
        catch (e3) {
            diag.errors.push("reading output module name: " +
                             amvfxRenderErrText(e3));
        }
        diag.format = amvfxReadOutputFormat(om, diag);
        var ext = amvfxFormatExt(diag.format);
        if (!ext)
            ext = /^H\.264/i.test(diag.applied) ? ".mp4" : ".mov";
        stem = amvfxUniqueTempStem(safe);
        var expectedFile = new File(stem + ext);
        diag.expected = expectedFile.fsName;
        om.file = expectedFile;
        /* AE rewrites the extension to match the real format
         * (Lossless on Windows -> .avi): the read-back path is
         * the actual path for the gate, the return value and
         * cleanup -- never the guessed one. */
        try {
            if (om.file && om.file.fsName)
                diag.actual = om.file.fsName;
        } catch (e4) {
            diag.errors.push("reading back om.file: " +
                             amvfxRenderErrText(e4));
        }
        if (!diag.actual) diag.actual = diag.expected;
        rqItem.render = true;
        renderStarted = new Date().getTime();
        app.project.renderQueue.render();
        rqStatus = rqItem.status;
        diag.status = amvfxQueueStatusText(rqStatus);
        /* Re-read after the render too: the file AE actually
         * wrote wins over anything predicted before it. */
        try {
            var omAfter = rqItem.outputModules[1] || om;
            if (omAfter && omAfter.file && omAfter.file.fsName)
                diag.actual = omAfter.file.fsName;
            if (omAfter && omAfter.name)
                diag.omName = String(omAfter.name);
        } catch (e5) {
            diag.errors.push("reading back om.file after " +
                             "render: " + amvfxRenderErrText(e5));
        }
    } catch (e6) { renderError = e6; }
    try { if (rqItem) rqItem.remove(); }
    catch (e7) {
        diag.errors.push("removing render queue item: " +
                         amvfxRenderErrText(e7));
    }
    var restoreFailures = amvfxRestoreQueueItems(disabled);
    function fail(message) {
        var left = amvfxRemoveRenderFiles(
            stem, [diag.expected, diag.actual]);
        if (left.length)
            diag.errors.push("could not delete temp file(s): " +
                             left.join(", "));
        return {error: message + " " +
                amvfxRenderDiagnostics(diag),
                diagnostics: diag};
    }
    if (renderError) {
        diag.errors.push(amvfxRenderErrText(renderError));
        return fail("Could not render " + subject + ": " +
                    amvfxRenderErrText(renderError) + ".");
    }
    if (typeof RQItemStatus !== "undefined" &&
            rqStatus !== RQItemStatus.DONE) {
        return fail("Rendering " + subject + " did not finish " +
                    "(render queue status " + diag.status +
                    ") -- the partial temp movie was discarded, " +
                    "not used as the source.");
    }
    /* Freshness gate on the ACTUAL file (any of .avi/.mov/.mp4
     * -- extension alone never rejects). Siblings of the unique
     * stem were pre-deleted, so a fresh sibling is this render's
     * output even if the read-back path was wrong. */
    var gatePaths = [diag.actual, diag.expected];
    if (stem) {
        gatePaths.push(stem + ".mp4");
        gatePaths.push(stem + ".mov");
        gatePaths.push(stem + ".avi");
    }
    var winner = null;
    for (var gi = 0; gi < gatePaths.length && !winner; gi++) {
        var path = gatePaths[gi];
        if (!path) continue;
        var dup = false;
        for (var gj = 0; gj < gi; gj++)
            if (gatePaths[gj] === path) dup = true;
        if (dup) continue;
        var f = new File(path);
        if (f.exists && f.length > 0 &&
                (!f.modified ||
                 f.modified.getTime() >= renderStarted - 2000))
            winner = f;
    }
    if (!winner) {
        return fail("Rendering " + subject + " did not produce " +
                    "a fresh movie file.");
    }
    diag.actual = winner.fsName;
    var actualExt = "";
    var dot = diag.actual.lastIndexOf(".");
    if (dot >= 0) actualExt = diag.actual.slice(dot).toLowerCase();
    var formatName = diag.format || diag.applied || "default";
    var note;
    if (/h\.?264/i.test(diag.format) ||
            /^H\.264/i.test(diag.applied)) {
        note = "Precomp rendered to an H.264 temp movie " +
            "(template \"" + diag.applied + "\", Format \"" +
            formatName + "\", " + (actualExt || ".mp4") +
            "): the comp's layers/effects are baked in, but " +
            "alpha/transparency is flattened "
            "(H.264 has no alpha).";
    } else {
        note = "Precomp rendered to a " + formatName +
            " temp movie (template \"" + diag.applied +
            "\", Format \"" + formatName + "\", " +
            (actualExt || "unknown extension") +
            "): the comp's layers/effects are baked in; alpha " +
            "is preserved only if that template outputs " +
            "RGB+Alpha.";
    }
    if (diag.errors.length)
        note += " Template/output-module errors along the way: " +
            diag.errors.join(" | ") + ".";
    if (restoreFailures)
        note += " WARNING: " + restoreFailures + " render queue " +
            "item(s) could not be re-queued afterwards -- " +
            "re-check the Render column.";
    return {path: diag.actual, note: note,
            template: diag.applied, format: diag.format,
            diagnostics: diag};
}
/* AMVFX-RENDER-CORE-END */
/* Shared source resolution for the selected layer and for a
 * layer named by index (amvfxSelectedLayerSourceJson below):
 * footage resolves to its file, a precomp renders to a unique
 * temp movie (render-queue safety above). Returns
 * {path,start,end,note} or {error:"ERROR:..."}; subject names
 * the layer in every message ("The selected layer" keeps the
 * original wording byte-for-byte). */
function amvfxLayerSourceCore(comp, layer, warnings, subject,
                              renderSubject) {
        var src = layer.source;
        var range = layerFrameRange(layer, comp, src);
        var path = null;
        if (src instanceof FootageItem) {
            if (!src.file)
                return {error: "ERROR:" + subject + "'s footage has no file on disk (generated or missing footage). Pick a file instead."};
            path = src.file.fsName;
        } else if (src instanceof CompItem) {
            var safe = src.name.replace(/[^\w\- ]+/g, "_");
            var rendered = amvfxRenderCompCore(
                src, safe, renderSubject);
            if (rendered.error)
                return {error: "ERROR:" + rendered.error};
            warnings.push(rendered.note);
            path = rendered.path;
        } else {
            return {error: "ERROR:" + subject + " is not footage or a composition — solids, text, shapes and cameras can't be a pass source. Precompose it (Layer > Pre-compose) and use the precomp layer instead."};
        }
        return {path: path, start: range.start, end: range.end,
                note: amvfxJoinNotes([range.note].concat(warnings))};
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
        var res = amvfxLayerSourceCore(
            comp, layer, amvfxSelectedWarnings(sel, layer),
            "The selected layer", "the selected composition");
        if (res.error) return res.error;
        return 'OK:{"path":"' + amvfxEsc(res.path) + '","start":' +
               res.start + ',"end":' + res.end + ',"note":"' +
               amvfxEsc(res.note) + '"}';
    } catch (e) { return amvfxErr(e, "Selected clip lookup failed"); }
}

/* ---------- comp layers / stage shadow (unified workspace) ----
 * The panel's Stage workspace lists the active comp's layers so
 * the user can pick character / plate / AE light by index, build
 * a floor shadow under the character, resolve any picked layer
 * to a pass source, and drop relit frames directly above the
 * character layer. Indices are AE layer indices (1 = top) at
 * call time; they go stale if the stack is reordered between
 * listing and acting, so every entry point re-validates the
 * index and the layer kind it finds there. */
function amvfxStageNum(v, fallback) {
    var n = (typeof v === "number") ? v : parseFloat(v);
    return isFinite(n) ? n : fallback;
}
function amvfxStageClamp(v, lo, hi, fallback) {
    return Math.max(lo, Math.min(hi, amvfxStageNum(v, fallback)));
}
function amvfxJsonNum(v) {
    var n = amvfxStageNum(v, 0);
    return String(n === 0 ? 0 : n);  // never "-0" / NaN in JSON
}
function amvfxJsonBool(v) { return v ? "true" : "false"; }
function amvfxLayerHasMask(layer) {
    var names = ["ADBE Mask Parade", "Masks"], i, parade;
    for (i = 0; i < names.length; i++) {
        try {
            parade = layer.property(names[i]);
            if (parade && parade.numProperties > 0) return true;
        } catch (e) {}
    }
    return false;
}
function amvfxLayerHasRotobrush(layer) {
    /* Roto Brush lives in the effect parade; matchName or the
     * (possibly renamed) display name containing "roto",
     * case-insensitive, is the probe -- AE has no isRotobrush. */
    try {
        var fx = layer.property("ADBE Effect Parade");
        if (!fx) return false;
        for (var i = 1; i <= fx.numProperties; i++) {
            var prop = fx.property(i);
            if (!prop) continue;
            var tag = String(prop.matchName || "") + " " +
                      String(prop.name || "") + " " +
                      String(prop.displayName || "");
            if (tag.toLowerCase().indexOf("roto") !== -1)
                return true;
        }
    } catch (e) {}
    return false;
}
function amvfxLayerHasAlpha(layer) {
    /* AE reports alpha inconsistently across layer/source
     * objects and versions; probe each, false = none reported
     * (not proof the pixels are opaque). */
    var src = null;
    try { src = layer.source; } catch (e) {}
    if (layer && typeof layer.hasAlpha === "boolean")
        return layer.hasAlpha;
    if (src && typeof src.hasAlpha === "boolean")
        return src.hasAlpha;
    try {
        if (src && src.mainSource &&
                typeof src.mainSource.hasAlpha === "boolean")
            return src.mainSource.hasAlpha;
    } catch (e2) {}
    return false;
}
/* Kind classification, most specific first. instanceof guards
 * are typeof-checked so a mock/older AE without a layer class
 * degrades to the source-based kinds instead of throwing.
 * adjustment/null/guide are layer flags and outrank the source
 * kinds (an adjustment layer's source is a solid, a guide
 * layer is excluded from render whatever its source is). */
function amvfxLayerKind(layer) {
    if (!layer) return "other";
    try {
        if (typeof LightLayer !== "undefined" &&
                layer instanceof LightLayer) return "light";
        if (typeof CameraLayer !== "undefined" &&
                layer instanceof CameraLayer) return "camera";
        if (typeof ShapeLayer !== "undefined" &&
                layer instanceof ShapeLayer) return "shape";
        if (typeof TextLayer !== "undefined" &&
                layer instanceof TextLayer) return "text";
    } catch (e) {}
    try { if (layer.adjustmentLayer) return "adjustment"; }
    catch (e2) {}
    try { if (layer.nullObject) return "null"; } catch (e3) {}
    try { if (layer.guideLayer) return "guide"; } catch (e4) {}
    var src = null;
    try { src = layer.source; } catch (e5) {}
    try {
        if (typeof CompItem !== "undefined" &&
                src instanceof CompItem) return "comp";
        if (typeof FootageItem !== "undefined" &&
                src instanceof FootageItem) {
            try {
                if (typeof SolidSource !== "undefined" &&
                        src.mainSource instanceof SolidSource)
                    return "solid";
            } catch (e6) {}
            var hasVideo = src.hasVideo !== false &&
                layer.hasVideo !== false;
            var hasAudio = src.hasAudio === true ||
                layer.hasAudio === true;
            if (hasAudio && !hasVideo) return "audio";
            /* Still footage reports no duration (same test
             * layerFrameRange uses); timed footage is video. */
            return (src.duration > 0) ? "video" : "image";
        }
    } catch (e7) {}
    try {
        if (layer.hasAudio === true && layer.hasVideo === false)
            return "audio";
    } catch (e8) {}
    return "other";
}
function amvfxActiveCompOrNull() {
    try {
        var comp = app.project.activeItem;
        if (typeof CompItem !== "undefined" &&
                comp instanceof CompItem) return comp;
    } catch (e) {}
    return null;
}
/* OK:{comp,width,height,time,layers:[{index,name,kind,selected,
 * enabled,threeD,locked,hasMask,rotobrush,hasAlpha,inPoint,
 * outPoint,startTime}]} -- times in comp seconds. */
function amvfxCompLayersJson(json) {
    try {
        var comp = amvfxActiveCompOrNull();
        if (!comp)
            return "ERROR:No active composition — open a " +
                   "composition in After Effects first; no " +
                   "layer list was read.";
        var rows = [], i, layer;
        for (i = 1; i <= comp.numLayers; i++) {
            layer = comp.layer(i);
            if (!layer) continue;
            rows.push(
                '{"index":' + i +
                ',"name":"' + amvfxEsc(layer.name || "") + '"' +
                ',"kind":"' + amvfxLayerKind(layer) + '"' +
                ',"selected":' + amvfxJsonBool(layer.selected) +
                ',"enabled":' +
                    amvfxJsonBool(layer.enabled !== false) +
                ',"threeD":' + amvfxJsonBool(layer.threeDLayer) +
                ',"locked":' + amvfxJsonBool(layer.locked) +
                ',"hasMask":' +
                    amvfxJsonBool(amvfxLayerHasMask(layer)) +
                ',"rotobrush":' +
                    amvfxJsonBool(amvfxLayerHasRotobrush(layer)) +
                ',"hasAlpha":' +
                    amvfxJsonBool(amvfxLayerHasAlpha(layer)) +
                ',"inPoint":' + amvfxJsonNum(layer.inPoint) +
                ',"outPoint":' + amvfxJsonNum(layer.outPoint) +
                ',"startTime":' + amvfxJsonNum(layer.startTime) +
                '}');
        }
        return 'OK:{"comp":"' + amvfxEsc(comp.name || "") +
               '","width":' + amvfxJsonNum(comp.width) +
               ',"height":' + amvfxJsonNum(comp.height) +
               ',"time":' + amvfxJsonNum(comp.time) +
               ',"layers":[' + rows.join(",") + ']}';
    } catch (e) { return amvfxErr(e, "Comp layer list failed"); }
}
/* ---------- floor-shadow geometry (pure, mock-friendly) ------
 * Desktop sign convention, mirroring amvfx/character_stage.py
 * light_shadow_geometry: lightXYZ is the stage light position
 * [x,y,z] (or {x,y,z}) with x -2..2 left..right of the
 * character, y 0.05..3 height above the floor in character
 * heights, z -2..2 depth where +z is in front (camera side)
 * and -z behind the character. The shadow falls opposite the
 * light's horizontal offset: right light -> shadow left, back
 * light (z<0) -> toward camera (down-screen, +offsetY), front
 * light -> away behind (up-screen, -offsetY); a higher light
 * throws a shorter shadow. Length/opacity/softness formulas
 * are the desktop ones; pixel offsets scale length by
 * compHeight/4 (a character-height proxy -- the host does not
 * know the character's pixel height), with the toward/away
 * component foreshortened by the desktop 0.42 floor factor.
 * charCenter is [x,y] or {x,y} comp pixels and only anchors
 * tipX/tipY; offsets are centre-relative. */
function amvfxStageXYZ(lightXYZ) {
    var x, y, z;
    if (lightXYZ instanceof Array) {
        x = lightXYZ[0]; y = lightXYZ[1]; z = lightXYZ[2];
    } else if (lightXYZ) {
        x = lightXYZ.x; y = lightXYZ.y; z = lightXYZ.z;
    }
    return [amvfxStageClamp(x, -2, 2, 0.55),
            amvfxStageClamp(y, 0.05, 3, 1.35),
            amvfxStageClamp(z, -2, 2, 0.65)];
}
function amvfxShadowGeometry(lightXYZ, charCenter, compHeight) {
    var xyz = amvfxStageXYZ(lightXYZ);
    var x = xyz[0], y = xyz[1], z = xyz[2];
    var height = amvfxStageNum(compHeight, 1080);
    if (!(height > 0)) height = 1080;
    var cx = 0, cy = 0;
    if (charCenter instanceof Array) {
        cx = amvfxStageNum(charCenter[0], 0);
        cy = amvfxStageNum(charCenter[1], 0);
    } else if (charCenter) {
        cx = amvfxStageNum(charCenter.x, 0);
        cy = amvfxStageNum(charCenter.y, 0);
    }
    var horiz = Math.sqrt(x * x + z * z);
    var length = Math.max(0.12, Math.min(1.6,
        horiz / Math.max(y, 0.08) * 0.55));
    var dirX = horiz < 0.000001 ? 0 : -x / horiz;
    var dirScreenY = horiz < 0.000001 ? 0 : -z / horiz;
    var offsetX = dirX * length * height * 0.25;
    var offsetY = dirScreenY * length * height * 0.25 * 0.42;
    return {
        offsetX: offsetX, offsetY: offsetY,
        tipX: cx + offsetX, tipY: cy + offsetY,
        skewDeg: Math.atan2(offsetX, height * 0.5) *
                 180 / Math.PI,
        scaleY: 0.12 + 0.18 * length,
        opacityMult: Math.max(0.68, 1.05 - length * 0.25),
        softnessMult: 0.7 + length * 0.9,
        length: length, dirX: dirX, dirScreenY: dirScreenY,
        azimuthDeg: ((Math.atan2(x, z) * 180 / Math.PI) % 360 +
                     360) % 360,
        towardCamera: dirScreenY > 0.15,
        behindCharacter: dirScreenY < -0.15,
        lightX: x, lightY: y, lightZ: z};
}
/* Rig convention (amvfx.relight / character_stage
 * rig_key_light_position): azimuth 0 front / 90 right /
 * 180 back / 270 left, elevation degrees up. */
function amvfxRigShadowGeometry(azimuth, elevation, compHeight) {
    var az = amvfxStageNum(azimuth, 0) % 360;
    var el = amvfxStageClamp(elevation, -80, 85, 45);
    var azRad = az * Math.PI / 180, elRad = el * Math.PI / 180;
    var horiz = 1.6 * Math.cos(elRad);
    var xyz = [horiz * Math.sin(azRad),
               0.35 + (Math.sin(elRad) + 0.5) * 1.1,
               horiz * Math.cos(azRad)];
    var geo = amvfxShadowGeometry(xyz, [0, 0], compHeight);
    geo.azimuth = ((az % 360) + 360) % 360;
    geo.elevation = el;
    return geo;
}
/* AE light position -> stage XYZ, for the baked half of an
 * AE-light shadow (opacity/blur/return message) and mirrored
 * inside the live expressions: AE x right / y down / z into
 * the screen, half comp height = 1 stage unit (the relight
 * rig conversion), desktop +z toward camera so AE z past the
 * character (behind it) becomes negative; height is measured
 * from the character centre, +0.5 so a light at centre height
 * sits at mid-character. */
function amvfxAeLightStageXYZ(lightPos, charPos, compHeight) {
    var halfH = Math.max(amvfxStageNum(compHeight, 1080), 2) / 2;
    var lp = (lightPos instanceof Array) ? lightPos : [];
    var cp = (charPos instanceof Array) ? charPos : [];
    return amvfxStageXYZ([
        (amvfxStageNum(lp[0], 0) - amvfxStageNum(cp[0], 0)) / halfH,
        (amvfxStageNum(cp[1], 0) - amvfxStageNum(lp[1], 0)) / halfH +
            0.5,
        -(amvfxStageNum(lp[2], 0) - amvfxStageNum(cp[2], 0)) / halfH]);
}

/* Resolve one picked layer (by AE index) to a pass source,
 * like amvfxSelectedSourceJson but for the layer the Stage
 * workspace picked instead of the timeline selection.
 * OK:{path,start,end,note,index,layerName,kind,inPoint,
 * outPoint,startTime,compName}; start/end are source frames
 * (-1/-1 = whole file / still), times comp seconds. */
function amvfxSelectedLayerSourceJson(json) {
    try {
        var arg = amvfxParse(json) || {};
        var comp = amvfxActiveCompOrNull();
        if (!comp)
            return "ERROR:No active composition — open a " +
                   "composition in After Effects first; no " +
                   "layer source was read.";
        var index = arg.index;
        if (typeof index !== "number" || !isFinite(index) ||
                Math.floor(index) !== index || index < 1 ||
                index > comp.numLayers)
            return "ERROR:Layer index " + index + " is not a " +
                   "layer in comp \"" + comp.name + "\" (1.." +
                   comp.numLayers + ") — refresh the layer " +
                   "list and pick again.";
        var layer = comp.layer(index);
        var kind = amvfxLayerKind(layer);
        var subject = "Layer " + index + " (\"" + layer.name + "\")";
        if (kind !== "video" && kind !== "image" &&
                kind !== "comp") {
            if (kind === "light" || kind === "camera" ||
                    kind === "audio")
                return "ERROR:" + subject + " is a " + kind +
                       " layer, not a pass source — pick the " +
                       "character or plate layer instead.";
            return "ERROR:" + subject + " is a " + kind +
                   " layer — solids, text and shapes can't be " +
                   "a pass source directly. Precompose it " +
                   "(Layer > Pre-compose, move all attributes " +
                   "into the new composition), then pick the " +
                   "precomp layer.";
        }
        var warnings = [];
        var fxWarning = amvfxLayerEffectWarning(layer, subject);
        if (fxWarning) warnings.push(fxWarning);
        var res = amvfxLayerSourceCore(
            comp, layer, warnings, subject,
            subject + "'s precomp");
        if (res.error) return res.error;
        return 'OK:{"path":"' + amvfxEsc(res.path) +
               '","start":' + res.start + ',"end":' + res.end +
               ',"note":"' + amvfxEsc(res.note) +
               '","index":' + index +
               ',"layerName":"' + amvfxEsc(layer.name || "") +
               '","kind":"' + kind +
               '","inPoint":' + amvfxJsonNum(layer.inPoint) +
               ',"outPoint":' + amvfxJsonNum(layer.outPoint) +
               ',"startTime":' + amvfxJsonNum(layer.startTime) +
               ',"compName":"' + amvfxEsc(comp.name || "") + '"}';
    } catch (e) {
        return amvfxErr(e, "Layer source lookup failed");
    }
}
/* ---------- create stage shadow ---------- */
function amvfxTransformProp(layer, matchName, displayName) {
    var groups = ["ADBE Transform Group", "Transform"], g, prop;
    for (g = 0; g < groups.length; g++) {
        try {
            var group = layer.property(groups[g]);
            if (!group) continue;
            prop = group.property(matchName);
            if (prop) return prop;
            prop = group.property(displayName);
            if (prop) return prop;
        } catch (e) {}
    }
    return null;
}
function amvfxPropValueAt(prop, time) {
    if (!prop) return null;
    try { return prop.valueAtTime(time, false); }
    catch (e) {}
    try { return prop.value; } catch (e2) {}
    return null;
}
function amvfxExprNum(v) {
    var n = amvfxStageNum(v, 0);
    return String(Math.round(n * 10000) / 10000);
}
/* Expression layer reference: by name when the name is unique
 * in the comp (survives reordering, breaks on rename), else by
 * index (survives rename, breaks when layers are inserted or
 * reordered above it). The caller notes which was used. */
function amvfxExprLayerRef(comp, layer) {
    var name = String(layer.name || ""), count = 0, i;
    for (i = 1; i <= comp.numLayers; i++)
        if (comp.layer(i) && comp.layer(i).name === name) count++;
    if (name && count === 1)
        return {ref: 'thisComp.layer("' +
                     name.replace(/\\/g, "\\\\")
                         .replace(/"/g, '\\"') + '")',
                byName: true};
    return {ref: "thisComp.layer(" + layer.index + ")",
            byName: false};
}
function amvfxFindEffect(matchName, displayName) {
    try {
        for (var i = 0; i < app.effects.length; i++) {
            var e = app.effects[i];
            if (e.matchName === matchName) return e;
        }
        for (var j = 0; j < app.effects.length; j++) {
            var d = app.effects[j];
            if (String(d.displayName || "").toLowerCase() ===
                    displayName.toLowerCase()) return d;
        }
    } catch (err) {}
    return null;
}
function amvfxSetExpr(prop, expr, label, notes) {
    if (!prop) {
        notes.push(label + " property not found; left as the " +
                   "duplicate's value");
        return false;
    }
    try {
        prop.expression = expr;
        var err = "";
        try { err = String(prop.expressionError || ""); }
        catch (e) {}
        if (err)
            notes.push(label + " expression reports an error " +
                       "in AE: " + err);
        return true;
    } catch (e2) {
        notes.push(label + " expression could not be set (" +
                   e2.toString() + "); left as the duplicate's " +
                   "value");
        return false;
    }
}
/* Live AE-light geometry, the expression twin of
 * amvfxAeLightStageXYZ + amvfxShadowGeometry: reads the light
 * and character positions every frame, so moving either moves
 * the shadow. Sets cp/ox/oy/skewDeg/scaleFactor for the
 * position/skew/scale expressions that append their return. */
function amvfxAeShadowExprHead(charRef, lightRef, anchorCompX,
                               anchorCompY) {
    return "var cp = " + charRef + ".transform.position;\n" +
        "var lp = " + lightRef + ".transform.position;\n" +
        "var halfH = thisComp.height / 2;\n" +
        "var dx = Math.max(-2, Math.min(2, " +
            "(lp[0] - cp[0]) / halfH));\n" +
        "var dz = Math.max(-2, Math.min(2, " +
            "-(lp[2] - cp[2]) / halfH));\n" +
        "var dy = Math.max(0.05, Math.min(3, " +
            "(cp[1] - lp[1]) / halfH + 0.5));\n" +
        "var horiz = Math.sqrt(dx * dx + dz * dz);\n" +
        "var len = Math.max(0.12, Math.min(1.6, " +
            "horiz / Math.max(dy, 0.08) * 0.55));\n" +
        "var dirX = horiz < 0.000001 ? 0 : -dx / horiz;\n" +
        "var dirY = horiz < 0.000001 ? 0 : -dz / horiz;\n" +
        "var ox = dirX * len * thisComp.height * 0.25 + " +
            amvfxExprNum(anchorCompX) + ";\n" +
        "var oy = dirY * len * thisComp.height * 0.25 * 0.42 + " +
            amvfxExprNum(anchorCompY) + ";\n" +
        "var skewDeg = Math.atan2(dirX * len * " +
            "thisComp.height * 0.25, thisComp.height * 0.5) * " +
            "180 / Math.PI;\n" +
        "var scaleFactor = 0.12 + 0.18 * len;\n";
}
/* {characterIndex, plateIndex (0/omitted = none),
 *  lightSource:"rig"|"ae", lightIndex (ae), rig:{azimuth,
 *  elevation,name}, opacity 0..1 (default 0.55), softness
 *  blur px (default 12)} -> OK:<what was created, where, from
 *  which light, expression vs baked, limits>.
 * The shadow is a duplicate of the character layer, so masks
 * and effects -- rotobrush included -- carry over; existing
 * effects are kept (they run before the black Fill, so colour
 * work is overridden but alpha/shaping work still counts) and
 * Fill + Gaussian Blur are appended when probed in app.effects. */
function amvfxCreateStageShadowJson(json) {
    try {
        var arg = amvfxParse(json) || {};
        var comp = amvfxActiveCompOrNull();
        if (!comp)
            return "ERROR:No active composition — open the " +
                   "comp with the character layer first; no " +
                   "shadow was created.";
        function layerAt(index, role) {
            if (typeof index !== "number" || !isFinite(index) ||
                    Math.floor(index) !== index || index < 1 ||
                    index > comp.numLayers)
                return {error: "ERROR:" + role + " layer index " +
                    index + " is not a layer in comp \"" +
                    comp.name + "\" (1.." + comp.numLayers +
                    ") — refresh the layer list and pick again. " +
                    "No shadow was created."};
            return {layer: comp.layer(index)};
        }
        var charPick = layerAt(arg.characterIndex, "Character");
        if (charPick.error) return charPick.error;
        var character = charPick.layer;
        var charKind = amvfxLayerKind(character);
        if (charKind === "light" || charKind === "camera")
            return "ERROR:Character layer " + arg.characterIndex +
                   " (\"" + character.name + "\") is a " + charKind +
                   " layer — pick the character layer the " +
                   "shadow should fall from. No shadow was " +
                   "created.";
        var plate = null, plateIndex = arg.plateIndex || 0;
        if (plateIndex !== 0) {
            var platePick = layerAt(plateIndex, "Plate");
            if (platePick.error) return platePick.error;
            plate = platePick.layer;
            if (plateIndex === arg.characterIndex)
                return "ERROR:Plate and character are the same " +
                       "layer (" + plateIndex + " \"" +
                       plate.name + "\") — pick the background " +
                       "plate below the character, or no plate. " +
                       "No shadow was created.";
        }
        var lightSource = arg.lightSource ||
            (arg.lightIndex ? "ae" : "rig");
        if (lightSource !== "rig" && lightSource !== "ae")
            return "ERROR:lightSource \"" + lightSource +
                   "\" is not \"rig\" or \"ae\". No shadow was " +
                   "created.";
        var light = null, rig = arg.rig || {}, geo, sourceLabel;
        var charPos = amvfxPropValueAt(amvfxTransformProp(
            character, "ADBE Position", "Position"), comp.time);
        var charCenter = (charPos instanceof Array)
            ? charPos : [comp.width / 2, comp.height / 2, 0];
        if (lightSource === "ae") {
            var lightPick = layerAt(arg.lightIndex, "Light");
            if (lightPick.error) return lightPick.error;
            light = lightPick.layer;
            if (amvfxLayerKind(light) !== "light")
                return "ERROR:Light layer " + arg.lightIndex +
                       " (\"" + light.name + "\") is a " +
                       amvfxLayerKind(light) + " layer, not an " +
                       "AE light — pick a light layer, or use " +
                       "the rig light. No shadow was created.";
            var lightPos = amvfxPropValueAt(amvfxTransformProp(
                light, "ADBE Position", "Position"), comp.time);
            geo = amvfxShadowGeometry(
                amvfxAeLightStageXYZ(lightPos, charCenter,
                                     comp.height),
                charCenter, comp.height);
            sourceLabel = "AE light layer " + arg.lightIndex +
                " \"" + light.name + "\"";
        } else {
            geo = amvfxRigShadowGeometry(
                rig.azimuth, rig.elevation, comp.height);
            sourceLabel = "rig light" +
                (rig.name ? " \"" + rig.name + "\"" : "") +
                " (azimuth " + Math.round(geo.azimuth) +
                ", elevation " + Math.round(geo.elevation) + ")";
        }
        var notes = [];
        var opacity = amvfxStageNum(arg.opacity, 0.55);
        if (opacity < 0 || opacity > 1) {
            notes.push("opacity " + opacity + " clamped to " +
                       "0..1");
            opacity = Math.max(0, Math.min(1, opacity));
        }
        var softness = amvfxStageNum(arg.softness, 12);
        if (softness < 0 || softness > 200) {
            notes.push("softness " + softness + "px clamped " +
                       "to 0..200px");
            softness = Math.max(0, Math.min(200, softness));
        }
        var plateAbove = plate && plateIndex < arg.characterIndex;
        var plateImmediatelyBelow = plate &&
            plateIndex === arg.characterIndex + 1;
        var shadow = null;
        app.beginUndoGroup("AMVFX: stage shadow");
        try {
            shadow = character.duplicate();
            if (!shadow)
                throw new Error("Duplicating the character " +
                                "layer returned no layer");
            shadow.name = "AMVFX Shadow (" + character.name + ")";
            try { shadow.enabled = true; } catch (e0) {}
            try { shadow.locked = false; } catch (e1) {}
            try { shadow.guideLayer = false; } catch (e2) {}
            try {
                if (shadow.adjustmentLayer) {
                    shadow.adjustmentLayer = false;
                    notes.push("character was an adjustment " +
                               "layer; the shadow is not");
                }
            } catch (e3) {}
            /* Timing: duplicate() already copies it; re-assert
             * only values that differ so an exact copy is
             * never disturbed (AE clamps some in/out sets). */
            var timing = [["stretch", character.stretch],
                          ["startTime", character.startTime],
                          ["inPoint", character.inPoint],
                          ["outPoint", character.outPoint]], t;
            for (t = 0; t < timing.length; t++) {
                try {
                    if (isFinite(timing[t][1]) &&
                            Math.abs(shadow[timing[t][0]] -
                                     timing[t][1]) > 0.000001)
                        shadow[timing[t][0]] = timing[t][1];
                } catch (e4) {
                    notes.push("timing " + timing[t][0] +
                               " could not be copied (" +
                               e4.toString() + ")");
                }
            }
            /* Directly below the character (AE order: the
             * next index down). When the plate sits
             * immediately below the character that lands the
             * shadow between plate and character. */
            try { shadow.moveAfter(character); }
            catch (e5) {
                notes.push("moveAfter(character) failed (" +
                           e5.toString() + "); shadow left " +
                           "where duplicate() put it");
            }
            /* Anchor to the feet (bottom-centre of the source)
             * so the scaleY squash pivots on the floor line,
             * compensating the position offset by the anchor
             * move at the character's current scale. Skipped
             * (and named) when it cannot be done safely. */
            var anchorCompX = 0, anchorCompY = 0;
            var srcW = 0, srcH = 0;
            try {
                if (character.source) {
                    srcW = character.source.width || 0;
                    srcH = character.source.height || 0;
                }
            } catch (e6) {}
            var anchorProp = amvfxTransformProp(
                shadow, "ADBE Anchor Point", "Anchor Point");
            var anchorVal = amvfxPropValueAt(anchorProp, comp.time);
            var scaleVal = amvfxPropValueAt(amvfxTransformProp(
                character, "ADBE Scale", "Scale"), comp.time);
            var rotVal = amvfxPropValueAt(amvfxTransformProp(
                character, "ADBE Rotate Z", "Rotation"), comp.time);
            var parented = false;
            try { parented = !!character.parent; } catch (e7) {}
            if (srcW > 0 && srcH > 0 && anchorProp &&
                    anchorVal instanceof Array &&
                    scaleVal instanceof Array && !parented &&
                    !character.threeDLayer &&
                    Math.abs(amvfxStageNum(rotVal, 0)) < 0.01) {
                var newAnchor = [srcW / 2, srcH];
                try {
                    try { anchorProp.expression = ""; }
                    catch (e8) {}
                    anchorProp.setValue(newAnchor);
                    anchorCompX = (newAnchor[0] - anchorVal[0]) *
                        amvfxStageNum(scaleVal[0], 100) / 100;
                    anchorCompY = (newAnchor[1] - anchorVal[1]) *
                        amvfxStageNum(scaleVal[1], 100) / 100;
                } catch (e9) {
                    notes.push("anchor could not be moved to " +
                               "the feet (" + e9.toString() +
                               "); squash pivots on the " +
                               "duplicate's anchor");
                }
            } else {
                notes.push("anchor left as the character's " +
                           "(no source size, parented, 3D or " +
                           "rotated character); move it to the " +
                           "feet for a floor pivot");
            }
            /* Effects: keep the duplicate's (masks/rotobrush
             * included), append black Fill + Gaussian Blur
             * when probed in app.effects. */
            var blurPx = Math.round(
                softness * geo.softnessMult * 10) / 10;
            var parade = null;
            try { parade = shadow.property("ADBE Effect Parade"); }
            catch (e10) {}
            if (!parade) {
                notes.push("effect parade not found; no Fill/" +
                           "Blur added -- the shadow is an " +
                           "unmodified duplicate");
            } else {
                var fill = amvfxFindEffect("ADBE Fill", "Fill");
                if (!fill) {
                    notes.push("Fill effect (ADBE Fill) not " +
                               "found in app.effects; shadow " +
                               "not blackened -- add Fill " +
                               "manually");
                } else {
                    try {
                        var fillFx = parade.addProperty(
                            fill.matchName);
                        fillFx.name = "AMVFX Shadow Fill (black)";
                        var colorProp = null;
                        try {
                            colorProp = fillFx.property(
                                "ADBE Fill-0002") ||
                                fillFx.property(2);
                        } catch (e11) {}
                        if (colorProp) {
                            try {
                                colorProp.setValue([0, 0, 0, 1]);
                            } catch (e12) {
                                colorProp.setValue([0, 0, 0]);
                            }
                        } else {
                            notes.push("Fill colour property " +
                                       "not found; set Fill " +
                                       "to black manually");
                        }
                    } catch (e13) {
                        notes.push("adding Fill failed (" +
                                   e13.toString() + "); shadow " +
                                   "not blackened");
                    }
                }
                var blur = amvfxFindEffect(
                    "ADBE Gaussian Blur 2", "Gaussian Blur");
                if (!blur) {
                    notes.push("Gaussian Blur effect (ADBE " +
                               "Gaussian Blur 2) not found in " +
                               "app.effects; shadow edges left " +
                               "hard -- add blur manually");
                } else {
                    try {
                        var blurFx = parade.addProperty(
                            blur.matchName);
                        blurFx.name = "AMVFX Shadow Blur";
                        var blurProp = null;
                        try {
                            blurProp = blurFx.property(
                                "ADBE Gaussian Blur 2-0001") ||
                                blurFx.property(1);
                        } catch (e14) {}
                        if (blurProp) blurProp.setValue(blurPx);
                        else notes.push(
                            "blur amount property not found; " +
                            "set Blurriness to " + blurPx +
                            " manually");
                    } catch (e15) {
                        notes.push("adding Gaussian Blur " +
                                   "failed (" + e15.toString() +
                                   "); shadow edges left hard");
                    }
                }
            }
            var opacityPct = Math.round(
                opacity * geo.opacityMult * 1000) / 10;
            var opacityProp = amvfxTransformProp(
                shadow, "ADBE Opacity", "Opacity");
            if (opacityProp) {
                try {
                    try { opacityProp.expression = ""; }
                    catch (e16) {}
                    opacityProp.setValue(opacityPct);
                } catch (e17) {
                    notes.push("opacity could not be set (" +
                               e17.toString() + ")");
                }
            } else {
                notes.push("opacity property not found; shadow " +
                           "keeps the character's opacity");
            }
            /* Position / skew / scale. AE light: live
             * expressions reading light + character. Rig:
             * position/scale expressions link the character
             * with baked rig offsets, skew is a baked value;
             * changing the rig does not move this shadow. */
            var charRef = amvfxExprLayerRef(comp, character);
            var posProp = amvfxTransformProp(
                shadow, "ADBE Position", "Position");
            var scaleProp = amvfxTransformProp(
                shadow, "ADBE Scale", "Scale");
            var skewProp = amvfxTransformProp(
                shadow, "ADBE Skew", "Skew");
            var threeD = !!shadow.threeDLayer;
            var posTail = threeD
                ? "[cp[0] + ox, cp[1] + oy, cp[2]];"
                : "[cp[0] + ox, cp[1] + oy];";
            var scaleTail = threeD
                ? "[cs[0], cs[1] * scaleFactor, cs[2]];"
                : "[cs[0], cs[1] * scaleFactor];";
            if (lightSource === "ae") {
                var lightRef = amvfxExprLayerRef(comp, light);
                var head = amvfxAeShadowExprHead(
                    charRef.ref, lightRef.ref,
                    anchorCompX, anchorCompY);
                amvfxSetExpr(posProp, head + posTail,
                             "position", notes);
                amvfxSetExpr(skewProp, head + "skewDeg;",
                             "skew", notes);
                amvfxSetExpr(scaleProp, head +
                    "var cs = " + charRef.ref +
                    ".transform.scale;\n" + scaleTail,
                    "scale", notes);
                if (!charRef.byName || !lightRef.byName)
                    notes.push("a referenced layer name is " +
                               "not unique, so expressions " +
                               "reference it by index; " +
                               "inserting/reordering layers " +
                               "above it will retarget them");
                else
                    notes.push("expressions reference layers " +
                               "by name; renaming the character " +
                               "or light layer breaks them");
            } else {
                var rigHead =
                    "var cp = " + charRef.ref +
                    ".transform.position;\n" +
                    "var ox = " +
                    amvfxExprNum(geo.offsetX + anchorCompX) +
                    ";\nvar oy = " +
                    amvfxExprNum(geo.offsetY + anchorCompY) +
                    ";\nvar scaleFactor = " +
                    amvfxExprNum(geo.scaleY) + ";\n";
                amvfxSetExpr(posProp, rigHead + posTail,
                             "position", notes);
                amvfxSetExpr(scaleProp, rigHead +
                    "var cs = " + charRef.ref +
                    ".transform.scale;\n" + scaleTail,
                    "scale", notes);
                if (skewProp) {
                    try {
                        try { skewProp.expression = ""; }
                        catch (e18) {}
                        skewProp.setValue(
                            Math.round(geo.skewDeg * 100) / 100);
                    } catch (e19) {
                        notes.push("skew could not be set (" +
                                   e19.toString() + ")");
                    }
                } else {
                    notes.push("skew property not found; " +
                               "shadow not sheared");
                }
                notes.push(charRef.byName
                    ? "position/scale expressions reference " +
                      "the character by name; renaming it " +
                      "breaks them"
                    : "character name is not unique, so " +
                      "expressions reference it by index; " +
                      "inserting/reordering layers above it " +
                      "will retarget them");
            }
            try {
                var skewAxisProp = amvfxTransformProp(
                    shadow, "ADBE Skew Axis", "Skew Axis");
                if (skewAxisProp) skewAxisProp.setValue(0);
            } catch (e20) {}
            try { character.selected = false; } catch (e21) {}
            try { shadow.selected = true; } catch (e22) {}
            try {
                shadow.comment = "AMVFX stage shadow from " +
                    sourceLabel + "; duplicate of \"" +
                    character.name + "\" (masks/effects kept)";
            } catch (e23) {}
            var shadowIndex = shadow.index;
            app.endUndoGroup();
            var insertNote = "at layer " + shadowIndex +
                ", directly below character layer \"" +
                character.name + "\"";
            if (plateImmediatelyBelow)
                insertNote += ", between the character and " +
                    "plate \"" + plate.name + "\"";
            else if (plateAbove)
                insertNote += " -- NOTE plate \"" + plate.name +
                    "\" is ABOVE the character, so the shadow " +
                    "is not between plate and character and " +
                    "the plate may cover both; move the plate " +
                    "below the shadow";
            else if (plate)
                insertNote += " (plate \"" + plate.name +
                    "\" is further down the stack)";
            var modeNote = lightSource === "ae"
                ? "position/skew/scale are live expressions " +
                  "reading the AE light and character, so " +
                  "moving either moves the shadow; opacity/" +
                  "blur are baked from the light's current " +
                  "position"
                : "rig offsets are baked into position/scale " +
                  "expressions (character movement still " +
                  "carries the shadow) and skew is a baked " +
                  "value -- after changing the rig, " +
                  "re-create the shadow, or Build rig in AE " +
                  "and re-create it from that AE light for a " +
                  "live shadow";
            return "OK:Created \"" + shadow.name + "\" " +
                insertNote + " in comp \"" + comp.name +
                "\", from " + sourceLabel + "; " + modeNote +
                ". Offset " + Math.round(geo.offsetX) + "," +
                Math.round(geo.offsetY) + "px, skew " +
                Math.round(geo.skewDeg * 10) / 10 +
                "deg, scaleY x" +
                Math.round(geo.scaleY * 100) / 100 +
                ", opacity " + opacityPct + "%, blur " +
                blurPx + "px. Masks/effects (incl. rotobrush) " +
                "kept from the character; timing copied. " +
                "Limits: rotation/anchor are not live-linked" +
                (parented ? "; character is parented, so " +
                    "positions are parent-relative" : "") +
                (notes.length ? ". Notes: " +
                    notes.join("; ") : "") + ".";
        } catch (e24) {
            try { if (shadow) shadow.remove(); } catch (e25) {}
            app.endUndoGroup();
            throw e24;
        }
    } catch (e26) {
        return amvfxErr(e26, "Create stage shadow failed");
    }
}

/* ---------- import passes / build comps ---------- */
var AMVFX_PASSES = ["source", "alpha", "depth", "normal", "basecolor",
                    "roughness", "metallic", "specular", "ao"];

/* Output Module modes (v0.117+): a job is ONE of image sequence
 * (png/jpg/tif), per-pass video (mp4/mov/webm/mkv/avi) or multi-layer
 * EXR. Import must read manifest.json and accept every mode — the
 * old PNG-or-.mp4 scan imported nothing from a ProRes .mov, VP9
 * .webm, JPEG/TIFF-sequence or EXR job. Filesystem scan stays as
 * the fallback for pre-manifest jobs. */
var AMVFX_SEQ_EXTS = ["png", "jpg", "jpeg", "tif", "tiff", "exr"];
var AMVFX_VID_EXTS = ["mp4", "mov", "webm", "mkv", "avi"];
/* Sequence files are frame_<number>.<ext> ONLY (host audit #4):
 * any *.png in a pass folder (contact sheet, preview, stray
 * export) used to count as a frame and could be imported as
 * frame 0, and lexicographic sort put frame_10000 before
 * frame_9999, so AE's sequence detection started mid-shot.
 * Natural (numeric-run) sort keeps 9999 before 10000. */
function amvfxIsFrameFile(name) {
    return /^frame_\d+\.[^.]+$/i.test(String(name || ""));
}
function amvfxNaturalCompare(a, b) {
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
function amvfxSortedFiles(dir, exts) {
    var out = [];
    for (var i = 0; i < exts.length; i++) {
        var files = dir.getFiles("*." + exts[i]) || [];
        for (var j = 0; j < files.length; j++)
            if (files[j] instanceof File &&
                    amvfxIsFrameFile(files[j].name))
                out.push(files[j]);
    }
    out.sort(function (a, b) {
        return amvfxNaturalCompare(a.name, b.name);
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
/* Resume-aware Generate success (host audit #3): an identical
 * re-run is a verified cache hit in the engine and does NOT
 * rewrite manifest.json, so mtime-only success reported failure
 * over a complete job. Accept an unchanged manifest only when it
 * is a valid AMVFX manifest for THIS job: same input (name, and
 * size/mtime when the fingerprint recorded them), same pass set,
 * same canonical profile (gpu only counts when a Marigold pass
 * makes it matter, mirroring request_fingerprint), same trim.
 * Anything else is the stale-manifest case and still fails. The
 * speed profile is recorded only as effective sizes, so it cannot
 * be matched from here; a speed change regenerates in the engine
 * and is caught by the fresh-mtime path. */
function amvfxManifestMatchesJob(manifest, srcPath, chosen, profile,
                                 startFrame, endFrame) {
    if (!manifest || manifest.app !== "AMVFX") return false;
    if (!(manifest.frames > 0)) return false;
    var req = manifest.request;
    if (!req || !req.input) return false;
    var base = String(srcPath || "").split(/[\\\/]/).pop();
    if (manifest.input !== base || req.input.name !== base)
        return false;
    try {
        var srcFile = new File(srcPath);
        if (srcFile.exists) {
            if (req.input.size !== null &&
                    req.input.size !== undefined &&
                    req.input.size !== srcFile.length) return false;
            if (req.input.mtime_ns && srcFile.modified &&
                    Math.abs(req.input.mtime_ns / 1000000 -
                             srcFile.modified.getTime()) > 2000)
                return false;
        }
    } catch (e) {}
    function samePasses(list) {
        if (!list || list.length !== chosen.length) return false;
        for (var i = 0; i < chosen.length; i++) {
            var hit = false;
            for (var j = 0; j < list.length; j++)
                if (list[j] === chosen[i]) hit = true;
            if (!hit) return false;
        }
        return true;
    }
    if (!samePasses(manifest.passes) || !samePasses(req.passes))
        return false;
    var marigold = ["basecolor", "roughness", "metallic",
                    "specular", "normal"], wantsMarigold = false;
    for (var i = 0; i < chosen.length; i++)
        for (var j = 0; j < marigold.length; j++)
            if (chosen[i] === marigold[j]) wantsMarigold = true;
    var wantProfile = (profile === "gpu" && wantsMarigold)
        ? "gpu" : "lite";
    if (req.profile !== wantProfile) return false;
    var wantStart = startFrame >= 0 ? startFrame : 0;
    var wantEnd = endFrame >= 0 ? endFrame : 0;
    if (req.start_frame === null || req.start_frame === undefined) {
        if (startFrame >= 0) return false;  // trimmed, but no trim recorded
    } else if (req.start_frame !== wantStart) return false;
    if (req.end_frame === null || req.end_frame === undefined) {
        if (endFrame >= 0) return false;
    } else if (req.end_frame !== wantEnd) return false;
    return true;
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
/* Effective playback rate of a job: exports.fps (v0.185.0+),
 * else the request fingerprint's export_fps (pre-v0.185.0 jobs
 * recorded the SOURCE rate in manifest.fps while encoding pass
 * movies at the export rate), else manifest.fps. 0 = unknown.
 * Host audit #4: parseFloat trusted anything positive -- a
 * manifest fps of 1e9 / Infinity (or "24junk") built a comp at
 * that rate. Mirror pipeline.manifest_fps: finite numbers only
 * (no strings/bools), capped at 240, invalid candidates fall
 * through to the next named source, and the caller names the
 * fallback it used when no candidate is sane. */
function amvfxSaneFps(value) {
    if (typeof value !== "number" || !isFinite(value) || value <= 0)
        return 0;
    return Math.min(value, 240);
}
function amvfxFpsInfo(manifest) {
    if (!manifest) return {fps: 0, source: "fallback", capped: false};
    var exports_ = manifest.exports || {};
    var request = manifest.request || {};
    var candidates = [
        [exports_.fps, "exports.fps"],
        [request.export_fps, "request.export_fps"],
        [manifest.fps, "manifest.fps"]];
    for (var i = 0; i < candidates.length; i++) {
        var fps = amvfxSaneFps(candidates[i][0]);
        if (fps > 0)
            return {fps: fps, source: candidates[i][1],
                    capped: candidates[i][0] > 240};
    }
    return {fps: 0, source: "fallback", capped: false};
}
function amvfxManifestFps(manifest) {
    return amvfxFpsInfo(manifest).fps;
}
var AMVFX_LAST_FPS_NOTE = "";
function amvfxFpsNote(manifest, fallbackFps) {
    var info = amvfxFpsInfo(manifest);
    if (info.capped)
        return " (manifest fps capped at 240 fps; source: " +
               info.source + ")";
    if (!info.fps)
        return " (fps fallback: " + fallbackFps +
               " fps from the first imported pass; manifest fps " +
               "missing/invalid)";
    if (info.source !== "exports.fps")
        return " (fps fallback: " + info.fps + " fps from " +
               info.source + ")";
    return "";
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
    AMVFX_LAST_FPS_NOTE = "";
    AMVFX_LAST_MISSING = [];
    for (var i = 0; i < wanted.length; i++) {
        var item = null;
        try { item = amvfxImportPassItem(jobDir, wanted[i], manifest); }
        catch (e) {
            throw new Error("Importing pass '" + wanted[i] +
                            "' failed: " + e.toString());
        }
        if (item) {
            items.push({item: item, name: wanted[i]});
            if (!first) first = item;
        }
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
            items.push({item: exrItem, name: "exr"});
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
                  "sequences, per-pass movies .mp4/.mov/.webm/.mkv/.avi " +
                  "and exr/)") +
            ". Generate passes first.");
    var fps = amvfxManifestFps(manifest) || (first.frameRate || 30);
    AMVFX_LAST_FPS_NOTE = amvfxFpsNote(manifest, fps);
    var duration = Math.max(first.duration || 0, 0);
    if (manifest && manifest.frames > 0)
        duration = Math.max(duration, manifest.frames / fps);
    var comp = app.project.items.addComp(
        amvfxCompNameFromJob(jobDir) + (compSuffix || ""),
        first.width || 1920, first.height || 1080,
        first.pixelAspect || 1, Math.max(duration, 1 / fps), fps);
    /* Host audit #4: every pass used to stack ENABLED with AO /
     * the EXR on top, so the comp opened on an opaque data pass,
     * not the source plate. Source goes on top and enabled;
     * every other pass sits below as a guide layer, disabled
     * (visible in the timeline, never rendered). With no source
     * pass, the most viewable pass present (basecolor, else the
     * EXR, else the first pass) is the enabled hero so the comp
     * never opens blank. */
    var hero = null, heroNames = ["source", "basecolor", "exr"];
    for (var h = 0; h < heroNames.length && !hero; h++)
        for (var k = 0; k < items.length; k++)
            if (items[k].name === heroNames[h]) hero = items[k];
    if (!hero) hero = items[0];
    var stack = [hero];
    for (var m = 0; m < items.length; m++)
        if (items[m] !== hero) stack.push(items[m]);
    for (var j = stack.length - 1; j >= 0; j--) {
        var passLayer = comp.layers.add(stack[j].item);
        var isHero = stack[j] === hero;
        if (passLayer) {
            passLayer.enabled = isHero;
            try { passLayer.guideLayer = !isHero; } catch (e) {}
        }
    }
    comp.openInViewer();
    return comp;
}
/* ---------- split / rejoin scenes (manifest scene_cuts) ----------
 * Split: one comp per shot, named <base>_Scene01..., holding
 * every pass layer (source on top) copied from the built pass
 * comp and trimmed/shifted to that shot's frame range, so each
 * scene edits independently at comp time 0. Rejoin: a
 * <base>_Master comp sequencing the scene comps back to back.
 * The no-cuts guard runs BEFORE any import, so a job without
 * hard cuts creates nothing and says so by name. */
function amvfxScenePlan(manifest) {
    if (!manifest)
        return {error: "No manifest.json in the passes folder -- " +
            "Split Scenes needs the manifest's scene_cuts; " +
            "generate passes first. Nothing was created."};
    var frames = manifest.frames;
    if (typeof frames !== "number" || !isFinite(frames) ||
            frames < 2 || Math.floor(frames) !== frames)
        return {error: "Manifest has no usable frame count " +
            "(frames=" + frames + ") -- Split Scenes cannot " +
            "bound the scene ranges. Regenerate the job. " +
            "Nothing was created."};
    var raw = manifest.scene_cuts, cuts = [], dropped = 0, i, c;
    if (raw instanceof Array) {
        for (i = 0; i < raw.length; i++) {
            c = raw[i];
            if (typeof c === "number" && isFinite(c) &&
                    Math.floor(c) === c && c >= 1 && c < frames) {
                var seen = false;
                for (var j = 0; j < cuts.length; j++)
                    if (cuts[j] === c) seen = true;
                if (!seen) cuts.push(c); else dropped++;
            } else dropped++;
        }
    }
    if (!cuts.length)
        return {error: "No scene cuts in this job's manifest " +
            "(scene_cuts is empty or invalid) -- there is only " +
            "one shot, so there is nothing to split. Generate " +
            "a clip with a hard cut first. Nothing was created."};
    cuts.sort(function (a, b) { return a - b; });
    var bounds = [0].concat(cuts, [frames]), ranges = [];
    for (i = 0; i + 1 < bounds.length; i++)
        ranges.push([bounds[i], bounds[i + 1]]);
    return {frames: frames, cuts: cuts, ranges: ranges,
            dropped: dropped};
}
function amvfxSceneCompName(base, index, total) {
    var num = String(index + 1);
    var width = Math.max(2, String(total).length);
    while (num.length < width) num = "0" + num;
    return base + "_Scene" + num;
}
function amvfxBuildSceneComps(baseComp, base, ranges) {
    var fps = baseComp.frameRate || 30, scenes = [];
    for (var s = 0; s < ranges.length; s++) {
        var start = ranges[s][0], end = ranges[s][1];
        var dur = Math.max((end - start) / fps, 1 / fps);
        var comp = app.project.items.addComp(
            amvfxSceneCompName(base, s, ranges.length),
            baseComp.width, baseComp.height,
            baseComp.pixelAspect || 1, dur, fps);
        /* Copy bottom-to-top: each copy lands on top, so the
         * scene stack matches the pass comp (source on top,
         * guides below). Trim: shift the layer so the scene's
         * first frame sits at comp time 0, then bound in/out
         * to the scene -- the source layer (and every pass)
         * shows exactly frames start..end-1. */
        for (var li = baseComp.numLayers; li >= 1; li--) {
            var srcLayer = baseComp.layer(li);
            var layer = srcLayer.copyToComp(comp);
            if (!layer) continue;
            layer.startTime = -start / fps;
            layer.inPoint = 0;
            layer.outPoint = dur;
            layer.enabled = srcLayer.enabled;
            try { layer.guideLayer = srcLayer.guideLayer; }
            catch (e) {}
        }
        scenes.push(comp);
    }
    return scenes;
}
function amvfxFindSceneComps(base, expected) {
    /* Newest comp wins per scene number, so re-running Split
     * then Rejoin sequences the latest split, not a stale one. */
    var prefix = base + "_Scene", byIndex = {}, maxIndex = 0;
    for (var i = 1; i <= app.project.numItems; i++) {
        var item = app.project.item(i);
        if (!(item instanceof CompItem)) continue;
        if (item.name.indexOf(prefix) !== 0) continue;
        var suffix = item.name.slice(prefix.length);
        if (!/^\d+$/.test(suffix)) continue;
        var index = parseInt(suffix, 10);
        if (index < 1) continue;
        byIndex[index] = item;
        if (index > maxIndex) maxIndex = index;
    }
    var total = expected || maxIndex, scenes = [], missing = [];
    for (var n = 1; n <= total; n++) {
        if (byIndex[n]) scenes.push(byIndex[n]);
        else missing.push(amvfxSceneCompName(base, n - 1, total));
    }
    return {scenes: scenes, missing: missing, total: total};
}
function amvfxBuildMasterComp(base, scenes) {
    var first = scenes[0], fps = first.frameRate || 30;
    var totalDur = 0, i;
    for (i = 0; i < scenes.length; i++)
        totalDur += Math.max(scenes[i].duration, 1 / fps);
    var master = app.project.items.addComp(
        base + "_Master", first.width, first.height,
        first.pixelAspect || 1, Math.max(totalDur, 1 / fps), fps);
    /* Add last-to-first (each add lands on top) so Scene01 is
     * the top layer; timing sequences them back to back. */
    var cursor = totalDur;
    for (i = scenes.length - 1; i >= 0; i--) {
        var dur = Math.max(scenes[i].duration, 1 / fps);
        cursor -= dur;
        var layer = master.layers.add(scenes[i]);
        layer.startTime = cursor;
        layer.inPoint = cursor;
        layer.outPoint = cursor + dur;
        layer.enabled = true;
    }
    master.openInViewer();
    return master;
}
/* Host audit #7: this null's sliders drive NOTHING -- no
 * expression reads them and the relit frames are already
 * rendered. It used to be named "AMVFX Relight Controls" with
 * only the key light recorded, so tweaking it looked like it
 * should re-light the comp and fill/rim/back were lost. Now it
 * is labelled record-only in its name and every control, and
 * records ALL lights (enabled/azimuth/elevation/intensity/
 * colour plus an x/y point derived from azimuth/elevation,
 * the same handle mapping the CEP preview uses) and the look.
 * To change the look, re-render in Relight Studio. */
/* AMVFX_RIG_CORE_BEGIN */
function amvfxLightXY(comp, azimuth, elevation) {
    var az = parseFloat(azimuth), el = parseFloat(elevation);
    if (!isFinite(az)) az = 0;
    if (!isFinite(el)) el = 0;
    var w = (comp && comp.width) || 1920;
    var h = (comp && comp.height) || 1080;
    return [w * (0.5 + 0.42 * Math.sin(az * Math.PI / 180)),
            h * (0.5 - 0.42 * Math.sin(el * Math.PI / 180))];
}
function amvfxRelightControls(comp, settings) {
    settings = settings || {};
    var lights = settings.lights || [];
    var ctrl = comp.layers.addNull();
    ctrl.name = "AMVFX Relight Controls (record only \u2014 " +
                "re-render to change)";
    ctrl.label = 9;
    function sliderCtl(name, val) {
        var fx = ctrl.property("ADBE Effect Parade")
                     .addProperty("ADBE Slider Control");
        fx.name = name + " (record only)";
        var v = parseFloat(val);
        fx.property(1).setValue(isFinite(v) ? v : 0);
    }
    function colorCtl(name, hex) {
        var fx = ctrl.property("ADBE Effect Parade")
                     .addProperty("ADBE Color Control");
        fx.name = name + " (record only)";
        var h = String(hex || "#ffffff").replace("#", "");
        if (!/^[0-9a-fA-F]{6}$/.test(h)) h = "ffffff";
        fx.property(1).setValue([
            parseInt(h.substring(0, 2), 16) / 255,
            parseInt(h.substring(2, 4), 16) / 255,
            parseInt(h.substring(4, 6), 16) / 255, 1]);
    }
    function pointCtl(name, azimuth, elevation) {
        var fx = ctrl.property("ADBE Effect Parade")
                     .addProperty("ADBE Point Control");
        fx.name = name + " (record only)";
        fx.property(1).setValue(
            amvfxLightXY(comp, azimuth, elevation));
    }
    var seen = {};
    var count = Math.min(lights.length, 12);
    for (var i = 0; i < count; i++) {
        var light = lights[i] || {};
        var label = String(light.name || ("light" + (i + 1)))
            .replace(/[^A-Za-z0-9 _-]/g, "").slice(0, 32) ||
            ("light" + (i + 1));
        var base = label, suffix = 2;
        while (seen[label]) label = base + "-" + (suffix++);
        seen[label] = true;
        label = label.charAt(0).toUpperCase() + label.slice(1);
        sliderCtl(label + " Enabled", light.enabled === false ? 0 : 1);
        sliderCtl(label + " Azimuth", light.azimuth);
        sliderCtl(label + " Elevation", light.elevation);
        sliderCtl(label + " Intensity", light.intensity);
        colorCtl(label + " Colour", light.color);
        pointCtl(label + " Position x/y",
                 light.azimuth, light.elevation);
    }
    var look = [["Cel Steps", settings.cel_steps],
                ["Exposure", settings.exposure],
                ["Contrast", settings.contrast],
                ["Ambient", settings.ambient_intensity],
                ["Specular", settings.specular_strength],
                ["AO Strength", settings.ao_strength],
                ["Cast Shadows", settings.shadow_strength],
                ["Rim Strength", settings.rim_strength],
                ["Line-art Preserve", settings.lineart_preserve],
                ["Rays / Glow", settings.glow_strength]];
    for (var li = 0; li < look.length; li++)
        if (look[li][1] !== undefined && look[li][1] !== null)
            sliderCtl(look[li][0], look[li][1]);
    return ctrl;
}
/* ---------- relight rig: AE comp lights <-> AMVFX settings ----
 * Research #13. Read comp lights scans the active comp's light
 * layers (position/colour/intensity/type at the playhead) and
 * converts them to AMVFX relight settings; Build rig creates
 * labelled AE light layers + the record-only controls null from
 * the current relight settings (inverse mapping). The formulas
 * mirror amvfx/relight.py (ae_lights_to_relight_settings /
 * relight_settings_to_ae_lights), the canonical tested version:
 * AE pixels x right / y down / z into the screen, position
 * relative to comp centre, half comp height = 1 plate unit;
 * AMVFX azimuth 0 front / 90 right / 180 back, elevation up;
 * AE intensity percent / 100; AE spot cone is the full angle,
 * AMVFX cone_angle the half-angle; rim builds as a point light
 * with kind=rim (and wrap) in its layer comment. AE lights do
 * not change AMVFX-rendered frames: Read syncs the panel from
 * the comp, Build mirrors the panel into the comp for AE 3D
 * work, and re-rendering is still what changes the relit look. */
function amvfxRigNum(v, fallback) {
    var n = (typeof v === "number") ? v : parseFloat(v);
    return isFinite(n) ? n : fallback;
}
function amvfxRigClamp(v, lo, hi, fallback) {
    return Math.max(lo, Math.min(hi, amvfxRigNum(v, fallback)));
}
function amvfxRigHex(color, notes, name) {
    if (typeof color === "string" &&
            /^#[0-9a-fA-F]{6}$/.test(color))
        return color.toLowerCase();
    if (color instanceof Array && color.length >= 3) {
        var out = "#", i, c;
        for (i = 0; i < 3; i++) {
            c = Math.round(amvfxRigClamp(color[i], 0, 1, 1) * 255);
            out += (c < 16 ? "0" : "") + c.toString(16);
        }
        return out;
    }
    notes.push(name + " colour is not a colour; using #ffffff");
    return "#ffffff";
}
function amvfxRigName(raw, index, seen, notes) {
    var name = String(raw || "")
        .replace(/^\s+|\s+$/g, "");
    if (name.toLowerCase().indexOf("amvfx ") === 0)
        name = name.slice(6).replace(/^\s+|\s+$/g, "");
    name = name.replace(/[^A-Za-z0-9 _-]/g, "")
        .replace(/^\s+|\s+$/g, "").slice(0, 32);
    if (!name) {
        name = "light" + (index + 1);
        notes.push("light " + (index + 1) +
                   " has no usable name; calling it " + name);
    }
    var base = name, suffix = 2;
    while (seen[name]) name = (base + "-" + (suffix++)).slice(0, 32);
    if (name !== base)
        notes.push("duplicate light name " + base +
                   " renamed to " + name);
    seen[name] = true;
    return name;
}
function amvfxAeLightsToSettings(lights, width, height, base) {
    var notes = [], seen = {}, converted = [], ambient = null;
    var halfH = height / 2, i, light, name, type;
    for (i = 0; i < lights.length; i++) {
        light = lights[i] || {};
        type = String(light.type || "").toLowerCase();
        name = amvfxRigName(light.name, i, seen, notes);
        if (type === "ambient") {
            if (ambient) {
                notes.push(name + ": extra AE ambient light " +
                           "ignored (the first ambient wins)");
                continue;
            }
            var ambPct = amvfxRigNum(light.intensity, 100);
            if (ambPct < 0)
                notes.push(name + ": negative AE ambient " +
                           "intensity (" + ambPct +
                           "%) clamped to 0");
            ambient = {
                ambient_color: amvfxRigHex(light.color, notes, name),
                ambient_intensity: amvfxRigClamp(
                    Math.max(0, ambPct) / 100, 0, 10, 0.22)};
            continue;
        }
        if (converted.length >= 12) {
            notes.push("more than 12 lights in the comp; " +
                       "the rest were not read");
            break;
        }
        if (type !== "point" && type !== "spot" &&
                type !== "parallel") {
            notes.push(name + ": AE light type " +
                       (type || "unknown") +
                       " has no AMVFX equivalent; skipped");
            continue;
        }
        var kind = (type === "spot") ? "spot" : "point";
        var comment = String(light.comment || "")
            .replace(/\s/g, "").toLowerCase();
        if (comment.indexOf("kind=rim") >= 0) kind = "rim";
        if (type === "parallel")
            notes.push(name + ": AE parallel light read as a " +
                       "point light at its layer position " +
                       "(AMVFX has no parallel kind)");
        var pos = (light.position instanceof Array &&
                   light.position.length >= 2)
            ? light.position : [width / 2, height / 2, 0];
        var px = (amvfxRigNum(pos[0], width / 2) - width / 2) / halfH;
        var py = (height / 2 - amvfxRigNum(pos[1], height / 2)) / halfH;
        var pz = -amvfxRigNum(pos[2], 0) / halfH;
        var dist = Math.sqrt(px * px + py * py + pz * pz);
        var azimuth = 0, elevation = 0;
        if (dist < 0.000001) {
            notes.push(name + ": light sits at the comp centre, " +
                       "so its direction is undefined; read as " +
                       "front (azimuth 0, elevation 0)");
            dist = 0.05;
        } else {
            azimuth = Math.atan2(px, pz) * 180 / Math.PI;
            azimuth = ((azimuth % 360) + 360) % 360;
            elevation = Math.asin(Math.max(-1, Math.min(1,
                py / dist))) * 180 / Math.PI;
        }
        var pct = amvfxRigNum(light.intensity, 100);
        if (pct < 0)
            notes.push(name + ": negative AE intensity (" + pct +
                       "%, 'nonlight') has no AMVFX equivalent; " +
                       "clamped to 0");
        var wrapMatch = /wrap=([0-9]*\.?[0-9]+)/.exec(comment);
        var out = {
            name: name,
            enabled: light.enabled !== false,
            azimuth: azimuth, elevation: elevation,
            distance: amvfxRigClamp(dist, 0.05, 100, 2.2),
            radius: 2.5,
            color: amvfxRigHex(light.color, notes, name),
            intensity: amvfxRigClamp(
                Math.max(0, pct) / 100, 0, 100, 1),
            wrap: wrapMatch
                ? amvfxRigClamp(parseFloat(wrapMatch[1]), 0, 1, 0.35)
                : (kind === "rim" ? 0.15 : 0.35),
            kind: kind, x: 0, y: 0,
            cone_angle: 45, cone_softness: 0.4};
        if (typeof light.radius === "number" && light.radius > 0)
            out.radius = amvfxRigClamp(
                light.radius / halfH, 0.05, 100, 2.5);
        if (kind === "spot") {
            if (typeof light.cone_angle === "number")
                out.cone_angle = amvfxRigClamp(
                    light.cone_angle / 2, 1, 180, 45);
            if (typeof light.cone_feather === "number")
                out.cone_softness = amvfxRigClamp(
                    light.cone_feather / 100, 0, 1, 0.4);
            var poi = light.point_of_interest;
            if (poi instanceof Array && poi.length >= 2 &&
                    (Math.abs(amvfxRigNum(poi[0], width / 2) -
                              width / 2) > 1 ||
                     Math.abs(amvfxRigNum(poi[1], height / 2) -
                              height / 2) > 1))
                notes.push(name + ": spot aims at (" + poi[0] +
                           ", " + poi[1] + "), not the comp " +
                           "centre; AMVFX spots aim at the plate " +
                           "centre, so the cone is re-aimed there");
        }
        if (light.parented)
            notes.push(name + ": light is parented, so its " +
                       "position is parent-relative; the read " +
                       "direction assumes the parent sits at " +
                       "the comp origin");
        converted.push(out);
    }
    if (!converted.length && !ambient)
        return {error: "No usable light layers in the active " +
                "comp (point/spot/parallel/ambient) -- add a " +
                "light layer in After Effects first; relight " +
                "settings were not changed.", notes: notes};
    var settings = base || {};
    if (converted.length) settings.lights = converted;
    if (ambient) {
        settings.ambient_color = ambient.ambient_color;
        settings.ambient_intensity = ambient.ambient_intensity;
    }
    return {settings: settings, notes: notes,
            count: converted.length + (ambient ? 1 : 0)};
}
function amvfxRelightLightToAe(light, width, height) {
    var halfH = height / 2;
    var az = amvfxRigNum(light.azimuth, 0) * Math.PI / 180;
    var el = amvfxRigNum(light.elevation, 0) * Math.PI / 180;
    var d = Math.max(amvfxRigNum(light.distance, 2.2), 0.05);
    var px = Math.sin(az) * Math.cos(el) * d +
             amvfxRigNum(light.x, 0);
    var py = Math.sin(el) * d + amvfxRigNum(light.y, 0);
    var pz = Math.cos(az) * Math.cos(el) * d;
    var hex = String(light.color || "#ffffff").replace("#", "");
    if (!/^[0-9a-fA-F]{6}$/.test(hex)) hex = "ffffff";
    var name = String(light.name || "light")
        .replace(/[^A-Za-z0-9 _-]/g, "").slice(0, 32) || "light";
    var kind = (light.kind === "spot" || light.kind === "rim")
        ? light.kind : "point";
    return {
        name: "AMVFX " + name,
        type: (kind === "spot") ? "spot" : "point",
        kind: kind,
        position: [width / 2 + px * halfH,
                   height / 2 - py * halfH, -pz * halfH],
        point_of_interest: [width / 2, height / 2, 0],
        color: [parseInt(hex.substring(0, 2), 16) / 255,
                parseInt(hex.substring(2, 4), 16) / 255,
                parseInt(hex.substring(4, 6), 16) / 255],
        intensity: amvfxRigNum(light.intensity, 1) * 100,
        enabled: light.enabled !== false,
        cone_angle: Math.min(180,
            amvfxRigNum(light.cone_angle, 45) * 2),
        cone_feather: amvfxRigNum(light.cone_softness, 0.4) * 100,
        radius: amvfxRigNum(light.radius, 2.5) * halfH,
        comment: "AMVFX relight rig: kind=" + kind + " wrap=" +
                 amvfxRigNum(light.wrap, 0.35)};
}
function amvfxRelightSettingsToAeLights(settings, width, height) {
    var out = [], lights = (settings && settings.lights) || [];
    for (var i = 0; i < lights.length && i < 12; i++)
        out.push(amvfxRelightLightToAe(lights[i], width, height));
    var amb = amvfxRigNum(settings && settings.ambient_intensity, 0);
    if (amb > 0) {
        var hex = String((settings && settings.ambient_color) ||
                         "#8899bb").replace("#", "");
        if (!/^[0-9a-fA-F]{6}$/.test(hex)) hex = "8899bb";
        out.push({
            name: "AMVFX ambient", type: "ambient",
            kind: "ambient",
            position: [width / 2, height / 2, 0],
            point_of_interest: [width / 2, height / 2, 0],
            color: [parseInt(hex.substring(0, 2), 16) / 255,
                    parseInt(hex.substring(2, 4), 16) / 255,
                    parseInt(hex.substring(4, 6), 16) / 255],
            intensity: amb * 100, enabled: true,
            cone_angle: 90, cone_feather: 40, radius: 0,
            comment: "AMVFX relight rig: ambient"});
    }
    return out;
}
function amvfxRigPropValue(layer, groupNames, propNames, time) {
    for (var g = 0; g < groupNames.length; g++) {
        var group = null;
        try { group = groupNames[g]
                  ? layer.property(groupNames[g]) : layer; }
        catch (e) { group = null; }
        if (!group) continue;
        for (var p = 0; p < propNames.length; p++) {
            try {
                var prop = group.property(propNames[p]);
                if (!prop) continue;
                try { return prop.valueAtTime(time, false); }
                catch (e2) { return prop.value; }
            } catch (e3) {}
        }
    }
    return null;
}
function amvfxScanCompLights(comp) {
    var out = [], time = comp.time || 0;
    for (var i = 1; i <= comp.numLayers; i++) {
        var layer = comp.layer(i), type = null;
        try {
            if (typeof LightType !== "undefined") {
                if (layer.lightType === LightType.POINT)
                    type = "point";
                else if (layer.lightType === LightType.SPOT)
                    type = "spot";
                else if (layer.lightType === LightType.PARALLEL)
                    type = "parallel";
                else if (layer.lightType === LightType.AMBIENT)
                    type = "ambient";
                else if (layer.lightType !== undefined &&
                         layer.lightType !== null)
                    type = "environment";
            }
        } catch (e) { type = null; }
        if (!type) continue;
        var opts = ["ADBE Light Options Group", "Light Options"];
        out.push({
            name: layer.name, type: type,
            enabled: layer.enabled !== false,
            position: amvfxRigPropValue(layer,
                ["ADBE Transform Group", "Transform"],
                ["ADBE Position", "Position"], time),
            point_of_interest: amvfxRigPropValue(layer,
                ["ADBE Transform Group", "Transform"],
                ["ADBE Point of Interest",
                 "Point of Interest"], time),
            color: amvfxRigPropValue(layer, opts,
                ["ADBE Light Color", "Color"], time),
            intensity: amvfxRigPropValue(layer, opts,
                ["ADBE Light Intensity", "Intensity"], time),
            cone_angle: amvfxRigPropValue(layer, opts,
                ["ADBE Light Cone Angle", "Cone Angle"], time),
            cone_feather: amvfxRigPropValue(layer, opts,
                ["ADBE Light Cone Feather 2",
                 "ADBE Light Cone Feather",
                 "Cone Feather"], time),
            radius: amvfxRigPropValue(layer, opts,
                ["ADBE Light Falloff Start", "Radius"], time),
            parented: !!layer.parent,
            comment: String(layer.comment || "")});
    }
    return out;
}
function amvfxRigSetProp(layer, groupNames, propNames, value) {
    for (var g = 0; g < groupNames.length; g++) {
        var group = null;
        try { group = groupNames[g]
                  ? layer.property(groupNames[g]) : layer; }
        catch (e) { group = null; }
        if (!group) continue;
        for (var p = 0; p < propNames.length; p++) {
            try {
                var prop = group.property(propNames[p]);
                if (prop) { prop.setValue(value); return true; }
            } catch (e2) {}
        }
    }
    return false;
}
function amvfxBuildRelightRig(comp, settings, addControls) {
    /* Rebuild replaces the previous AMVFX rig (labelled light
     * layers + controls null) instead of stacking duplicates;
     * the caller wraps this in an undo group. Hand-made lights
     * are never touched. */
    var replaced = 0, i, layer;
    for (i = comp.numLayers; i >= 1; i--) {
        layer = comp.layer(i);
        var isRigLight = false;
        try {
            isRigLight = layer.lightType !== undefined &&
                layer.lightType !== null &&
                String(layer.comment || "")
                    .indexOf("AMVFX relight rig") >= 0;
        } catch (e) { isRigLight = false; }
        if (isRigLight ||
                String(layer.name || "").indexOf(
                    "AMVFX Relight Controls") === 0) {
            layer.remove();
            replaced++;
        }
    }
    var rig = amvfxRelightSettingsToAeLights(
        settings, comp.width, comp.height);
    var names = [];
    /* Add last-to-first: each new light lands on top, so the
     * first settings light (key) ends up topmost. */
    for (i = rig.length - 1; i >= 0; i--) {
        var spec = rig[i];
        layer = comp.layers.addLight(
            spec.name, [spec.position[0], spec.position[1]]);
        try {
            if (typeof LightType !== "undefined")
                layer.lightType = spec.type === "spot"
                    ? LightType.SPOT
                    : spec.type === "ambient"
                        ? LightType.AMBIENT : LightType.POINT;
        } catch (e2) {}
        amvfxRigSetProp(layer,
            ["ADBE Transform Group", "Transform"],
            ["ADBE Position", "Position"], spec.position);
        if (spec.type === "spot")
            amvfxRigSetProp(layer,
                ["ADBE Transform Group", "Transform"],
                ["ADBE Point of Interest",
                 "Point of Interest"], spec.point_of_interest);
        var opts = ["ADBE Light Options Group", "Light Options"];
        amvfxRigSetProp(layer, opts,
            ["ADBE Light Intensity", "Intensity"],
            spec.intensity);
        amvfxRigSetProp(layer, opts,
            ["ADBE Light Color", "Color"], spec.color);
        if (spec.type === "spot") {
            amvfxRigSetProp(layer, opts,
                ["ADBE Light Cone Angle", "Cone Angle"],
                spec.cone_angle);
            amvfxRigSetProp(layer, opts,
                ["ADBE Light Cone Feather 2",
                 "ADBE Light Cone Feather", "Cone Feather"],
                spec.cone_feather);
        }
        if (spec.radius > 0)
            amvfxRigSetProp(layer, opts,
                ["ADBE Light Falloff Start", "Radius"],
                spec.radius);
        layer.enabled = spec.enabled;
        try { layer.label = 9; } catch (e3) {}
        try { layer.comment = spec.comment; } catch (e4) {}
        names.unshift(spec.name);
    }
    if (addControls) addControls(comp, settings);
    return {names: names, replaced: replaced};
}

/* AMVFX_RIG_CORE_END */
/* AMVFX_TIMELINE_CORE_BEGIN */
/* ---------- timeline -> AE comp builder (v0.254.0) ----------
 * Consumes an amvfx-timeline document (kind "amvfx-timeline",
 * schema 1, amvfx/timeline.py): imports media (deduped by file
 * path), builds ONE comp at the timeline fps/size/duration and
 * stacks layers bottom-to-top with startTime/in/out derived
 * from start_frame/in_frame/duration_frames, so splits, cuts
 * and duplicates survive as separate trimmed AE layers.
 * Blend modes map to the BlendingMode enum (named fallback to
 * Normal when the enum member is unavailable), opacity (incl.
 * opacity keyframes), guide/enabled, adjustment/effect layers
 * (adjustmentLayer=true + probed built-in effects at defaults,
 * parameter translation named as not done), overlay solids /
 * gradients approximated (solid + Ramp effect when probed,
 * else a named solid), light layers via the existing relight
 * rig builder (opts.buildRig), relight layers as record-only
 * controls nulls (opts.addControls) or plain nulls, markers at
 * scene_cuts, ONE undo group. Every clamp/skip is named in the
 * returned notes -- nothing is silently dropped or retimed.
 * Media must resolve inside tl.job_dir; escaping layers are
 * skipped by name. This block is mirrored verbatim into the
 * CEP host, the ScriptUI panel and the generated desktop
 * transfer script (amvfx/host_detect.py extracts it between
 * the CORE markers), so keep it ES3 and dependency-light:
 * opts = {buildRig(comp, settings, addControls),
 *         addControls(comp, settings)} -- both optional. */
var AMVFX_TL_BLEND_MODES = {
    normal: "NORMAL", multiply: "MULTIPLY", screen: "SCREEN",
    overlay: "OVERLAY", add: "ADD", subtract: "SUBTRACT",
    divide: "DIVIDE", soft_light: "SOFT_LIGHT",
    hard_light: "HARD_LIGHT", color_dodge: "COLOR_DODGE",
    color_burn: "COLOR_BURN", linear_dodge: "LINEAR_DODGE",
    darken: "DARKEN", lighten: "LIGHTEN",
    difference: "DIFFERENCE"};
/* AMVFX post-effect type -> built-in AE effect candidates
 * (matchName, displayName). Probed against app.effects before
 * use; added at AE defaults with a note (the AMVFX value is
 * named, not translated -- the scales differ per effect). */
var AMVFX_TL_EFFECT_MAP = {
    blur_amount: [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    depth_blur: [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    diffusion: [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    saturation: [["ADBE HUE SATURATION", "Hue/Saturation"]],
    vibrance: [["ADBE HUE SATURATION", "Hue/Saturation"]],
    hue_shift: [["ADBE HUE SATURATION", "Hue/Saturation"]],
    grayscale: [["ADBE HUE SATURATION", "Hue/Saturation"],
                ["ADBE Black&White", "Black & White"]],
    temperature: [["ADBE CurvesCustom", "Curves"],
                  ["ADBE Tint", "Tint"]],
    tint: [["ADBE Tint", "Tint"],
           ["ADBE CurvesCustom", "Curves"]],
    highlights: [["ADBE CurvesCustom", "Curves"]],
    shadows_lift: [["ADBE CurvesCustom", "Curves"]],
    whites: [["ADBE CurvesCustom", "Curves"]],
    blacks: [["ADBE CurvesCustom", "Curves"]],
    lift: [["ADBE CurvesCustom", "Curves"]],
    gain: [["ADBE CurvesCustom", "Curves"],
           ["ADBE Exposure2", "Exposure"]],
    gamma: [["ADBE CurvesCustom", "Curves"],
            ["ADBE Exposure2", "Exposure"]],
    exposure: [["ADBE Exposure2", "Exposure"],
               ["ADBE CurvesCustom", "Curves"]],
    glow_strength: [["ADBE Glo2", "Glow"]],
    halation: [["ADBE Glo2", "Glow"]],
    sharpen: [["ADBE Sharpen", "Sharpen"]],
    clarity: [["ADBE Sharpen", "Sharpen"],
              ["ADBE CurvesCustom", "Curves"]],
    invert: [["ADBE Invert", "Invert"]]};
var AMVFX_TL_SEQ_EXTS = ["png", "jpg", "jpeg", "tif", "tiff",
                         "exr"];
var AMVFX_TL_VID_EXTS = ["mp4", "mov", "webm", "mkv", "avi"];
function amvfxTlNum(v, fallback) {
    var n = (typeof v === "number") ? v : parseFloat(v);
    return isFinite(n) ? n : fallback;
}
function amvfxTlInt(v, fallback) {
    var n = amvfxTlNum(v, NaN);
    return isFinite(n) ? Math.floor(n) : fallback;
}
function amvfxTlClamp(v, lo, hi) {
    return Math.min(hi, Math.max(lo, v));
}
function amvfxTlHexRgb(hex, fallback) {
    var h = String(hex || "").replace("#", "");
    if (h.length === 3)
        h = h.charAt(0) + h.charAt(0) + h.charAt(1) +
            h.charAt(1) + h.charAt(2) + h.charAt(2);
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return fallback;
    return [parseInt(h.substring(0, 2), 16) / 255,
            parseInt(h.substring(2, 4), 16) / 255,
            parseInt(h.substring(4, 6), 16) / 255];
}
function amvfxTlStringify(value) {
    if (value === null || value === undefined) return "null";
    if (typeof value === "number")
        return isFinite(value) ? String(value) : "null";
    if (typeof value === "boolean")
        return value ? "true" : "false";
    if (typeof value === "string")
        return '"' + String(value).replace(/\\/g, "\\\\")
            .replace(/"/g, '\\"').replace(/\r/g, "\\r")
            .replace(/\n/g, "\\n")
            .replace(/[\u0000-\u001f]/g, " ") + '"';
    var parts = [], i;
    if (value instanceof Array) {
        for (i = 0; i < value.length; i++)
            parts.push(amvfxTlStringify(value[i]));
        return "[" + parts.join(",") + "]";
    }
    for (var key in value)
        if (value.hasOwnProperty(key))
            parts.push(amvfxTlStringify(key) + ":" +
                       amvfxTlStringify(value[key]));
    return "{" + parts.join(",") + "}";
}
function amvfxTlNormPath(p) {
    return String(p || "").replace(/\\/g, "/")
        .replace(/\/+$/, "");
}
/* Resolve media inside jobDir. Returns {path} or {error} --
 * absolute media outside the job and ".." escapes are refused
 * (a crafted timeline must not import arbitrary files). */
function amvfxTlResolveMedia(jobDir, media) {
    var root = amvfxTlNormPath(jobDir);
    if (!root) return {error: "timeline has no job_dir, so " +
        "media '" + media + "' cannot be resolved"};
    var raw = String(media || "").replace(/\\/g, "/");
    var isAbs = raw.charAt(0) === "/" ||
        /^[A-Za-z]:\//.test(raw);
    var joined = isAbs ? raw : root + "/" + raw;
    var parts = joined.split("/"), out = [], i, part;
    for (i = 0; i < parts.length; i++) {
        part = parts[i];
        if (part === "" || part === ".") {
            if (i === 0 && joined.charAt(0) === "/")
                out.push("");
            continue;
        }
        if (part === "..") {
            if (out.length > 1 ||
                    (out.length === 1 && out[0] !== "" &&
                     !/^[A-Za-z]:$/.test(out[0])))
                out.pop();
            else return {error: "media '" + media +
                "' escapes the job folder " + root};
            continue;
        }
        out.push(part);
    }
    var resolved = out.join("/");
    var rootLow = root.toLowerCase(), resLow =
        resolved.toLowerCase();
    if (resLow !== rootLow &&
            resLow.indexOf(rootLow + "/") !== 0)
        return {error: "media '" + media +
            "' escapes the job folder " + root};
    return {path: resolved};
}
function amvfxTlNaturalCompare(a, b) {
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
function amvfxTlSeqFiles(dir) {
    var out = [], i, j, files;
    for (i = 0; i < AMVFX_TL_SEQ_EXTS.length; i++) {
        try { files = dir.getFiles("*." +
                  AMVFX_TL_SEQ_EXTS[i]) || []; }
        catch (e) { files = []; }
        for (j = 0; j < files.length; j++)
            if (files[j] instanceof File &&
                    /^frame_\d+\.[^.]+$/i.test(files[j].name))
                out.push(files[j]);
    }
    out.sort(function (a, b) {
        return amvfxTlNaturalCompare(a.name, b.name); });
    return out;
}
/* Import one media ref, deduped by resolved file path in
 * cache: a folder is an image sequence (frame_* files), a
 * frame_* file imports as its sequence, an extensionless ref
 * falls back to per-pass movies. Returns {item} or {error}. */
function amvfxTlImportMedia(jobDir, media, fps, cache, label) {
    var resolved = amvfxTlResolveMedia(jobDir, media);
    if (resolved.error) return resolved;
    var path = resolved.path;
    var key = path.toLowerCase();
    if (cache[key]) return {item: cache[key], deduped: true};
    var file = new File(path), dir = new Folder(path);
    var item = null, i, cand;
    try {
        if (dir.exists) {
            var seq = amvfxTlSeqFiles(dir);
            if (!seq.length)
                return {error: "media folder " + path +
                    " holds no frame_* sequence files"};
            var io = new ImportOptions(seq[0]);
            if (seq.length > 1) io.sequence = true;
            item = app.project.importFile(io);
            try {
                if (item.mainSource)
                    item.mainSource.conformFrameRate = fps;
            } catch (e1) {}
        } else if (file.exists) {
            var io2 = new ImportOptions(file);
            if (/^frame_\d+\.[^.]+$/i.test(file.name))
                io2.sequence = true;
            item = app.project.importFile(io2);
            if (io2.sequence) {
                try {
                    if (item.mainSource)
                        item.mainSource.conformFrameRate = fps;
                } catch (e2) {}
            }
        } else {
            for (i = 0; i < AMVFX_TL_VID_EXTS.length && !item;
                 i++) {
                cand = new File(path + "." +
                                AMVFX_TL_VID_EXTS[i]);
                if (cand.exists)
                    item = app.project.importFile(
                        new ImportOptions(cand));
            }
            if (!item)
                return {error: "media '" + media +
                    "' not found in the job folder (" + path +
                    " and per-pass movie variants)"};
        }
    } catch (e3) {
        return {error: "importing '" + media + "' failed: " +
                e3.toString()};
    }
    item.name = "AMVFX_" + String(label || media)
        .replace(/[\\\/]/g, "_");
    cache[key] = item;
    return {item: item};
}
function amvfxTlProbeEffects() {
    /* {matchName: effect, "display:<lower>": effect} from
     * app.effects (the official installed-effects list). */
    var map = {}, i, e;
    try {
        for (i = 0; i < app.effects.length; i++) {
            e = app.effects[i];
            if (e.matchName) map[e.matchName] = e;
            if (e.displayName)
                map["display:" +
                    String(e.displayName).toLowerCase()] = e;
        }
    } catch (err) {}
    return map;
}
function amvfxTlAddEffect(layer, type, value, probe, notes,
                          layerName) {
    var candidates = AMVFX_TL_EFFECT_MAP[type];
    if (!candidates) {
        notes.push(layerName + ": effect '" + type +
            "' has no built-in AE equivalent mapped; skipped " +
            "(re-render in AMVFX for this look)");
        return false;
    }
    var hit = null, i;
    for (i = 0; i < candidates.length && !hit; i++)
        hit = probe[candidates[i][0]] ||
            probe["display:" + candidates[i][1].toLowerCase()];
    if (!hit) {
        notes.push(layerName + ": effect '" + type +
            "' maps to " + candidates[0][1] + " (" +
            candidates[0][0] + ") but that effect was not " +
            "found in app.effects; skipped");
        return false;
    }
    try {
        var fx = layer.property("ADBE Effect Parade")
                      .addProperty(hit.matchName);
        fx.name = "AMVFX " + type + " (" + hit.displayName +
                  ", defaults)";
        notes.push(layerName + ": effect '" + type + "' added " +
            "as " + hit.displayName + " at AE defaults" +
            (value !== undefined && value !== null
                ? " (AMVFX value " + value + " not translated; " +
                  "tune in Effect Controls)" : ""));
        return true;
    } catch (e) {
        notes.push(layerName + ": adding " + hit.displayName +
            " for effect '" + type + "' failed: " +
            e.toString() + "; skipped");
        return false;
    }
}
function amvfxTlApplyLayerFx(layer, spec, probe, notes) {
    var effects = spec.effects || [], i, effect, params, value;
    if (!(effects instanceof Array)) {
        notes.push(spec.name + ": effects is not a list; " +
                   "ignored");
        return;
    }
    for (i = 0; i < effects.length; i++) {
        effect = effects[i] || {};
        params = effect.params || {};
        value = params.value !== undefined ? params.value
            : params[effect.type];
        amvfxTlAddEffect(layer, String(effect.type || ""),
                         value, probe, notes, spec.name);
    }
}
function amvfxTlSetTiming(layer, spec, fps, notes) {
    var start = spec._start, dur = spec._duration;
    var inFrame = Math.max(0, spec._in);
    try {
        layer.startTime = (start - inFrame) / fps;
        layer.outPoint = (start + dur) / fps;
        layer.inPoint = start / fps;
        layer.outPoint = (start + dur) / fps;
    } catch (e) {
        notes.push(spec.name + ": timing frames " + start +
            ".." + (start + dur) + " (in " + inFrame +
            ") could not be set exactly (" + e.toString() +
            "); check the layer trim");
    }
}
function amvfxTlSetCommon(layer, spec, fps, notes) {
    amvfxTlSetTiming(layer, spec, fps, notes);
    var blend = String(spec.blend || "normal");
    var member = AMVFX_TL_BLEND_MODES[blend];
    if (!member) {
        notes.push(spec.name + ": blend '" + blend +
            "' is not an AMVFX blend mode; using Normal");
    } else if (member !== "NORMAL") {
        var applied = false;
        try {
            if (typeof BlendingMode !== "undefined" &&
                    BlendingMode[member] !== undefined) {
                layer.blendingMode = BlendingMode[member];
                applied = true;
            }
        } catch (e) { applied = false; }
        if (!applied)
            notes.push(spec.name + ": blend '" + blend +
                "' (BlendingMode." + member + ") unavailable " +
                "in this AE; layer left on Normal");
    }
    var opacity = amvfxTlNum(spec.opacity, 100);
    var clamped = amvfxTlClamp(opacity, 0, 100);
    if (clamped !== opacity)
        notes.push(spec.name + ": opacity " + opacity +
            " clamped to " + clamped);
    var keyframes = spec.keyframes || [], opacityKeys = [],
        otherKeys = {}, i, kf;
    if (keyframes instanceof Array)
        for (i = 0; i < keyframes.length; i++) {
            kf = keyframes[i] || {};
            if (kf.property === "opacity" &&
                    isFinite(amvfxTlNum(kf.frame, NaN)) &&
                    isFinite(amvfxTlNum(kf.value, NaN)))
                opacityKeys.push(kf);
            else if (kf.property)
                otherKeys[String(kf.property)] = true;
        }
    try {
        var opacityProp = layer.property("ADBE Transform Group")
                               .property("ADBE Opacity");
        if (opacityKeys.length) {
            opacityKeys.sort(function (a, b) {
                return a.frame - b.frame; });
            for (i = 0; i < opacityKeys.length; i++) {
                kf = opacityKeys[i];
                var at = amvfxTlClamp(
                    amvfxTlInt(kf.frame, 0), 0,
                    Math.max(0, spec._frames - 1));
                if (at !== kf.frame)
                    notes.push(spec.name + ": opacity keyframe " +
                        "at frame " + kf.frame + " clamped to " +
                        at);
                opacityProp.setValueAtTime(at / fps,
                    amvfxTlClamp(amvfxTlNum(kf.value, 100),
                                 0, 100));
                // AMVFX easing governs the segment STARTING at its
                // keyframe (timeline.evaluate_keyframes): incoming
                // type comes from the PREVIOUS key, outgoing from
                // this one. HOLD/HOLD froze the previous segment
                // too, turning a fade-in into a pop at the hold key.
                try {
                    var prevHold = i > 0 &&
                        opacityKeys[i - 1].easing === "hold";
                    opacityProp.setInterpolationTypeAtKey(
                        i + 1,
                        prevHold ? KeyframeInterpolationType.HOLD
                                 : KeyframeInterpolationType.LINEAR,
                        kf.easing === "hold"
                            ? KeyframeInterpolationType.HOLD
                            : KeyframeInterpolationType.LINEAR);
                } catch (e2) {}
                if (kf.easing && kf.easing !== "hold" &&
                        kf.easing !== "linear") {
                    notes.push(spec.name + ": opacity keyframe " +
                        "easing '" + kf.easing + "' approximated " +
                        "as linear in AE");
                }
            }
        } else {
            opacityProp.setValue(clamped);
        }
    } catch (e3) {
        notes.push(spec.name + ": opacity could not be set (" +
            e3.toString() + ")");
    }
    for (var prop in otherKeys)
        if (otherKeys.hasOwnProperty(prop))
            notes.push(spec.name + ": '" + prop +
                "' keyframes are not transferred to AE; " +
                "skipped");
    try { layer.enabled = spec.enabled !== false; }
    catch (e4) {}
    try { layer.guideLayer = spec.guide === true; }
    catch (e5) {
        if (spec.guide === true)
            notes.push(spec.name + ": guide flag could not " +
                       "be set in this AE");
    }
}
/* Validate + normalise defensively. Throws (nothing created)
 * on a document that is not an amvfx-timeline; per-layer junk
 * is clamped/skipped with a named note instead. */
function amvfxTlPrepare(tl, notes) {
    if (!tl || typeof tl !== "object")
        throw new Error("timeline is not an object");
    if (tl.kind !== "amvfx-timeline")
        throw new Error("kind '" + tl.kind +
            "' is not 'amvfx-timeline' -- nothing was created");
    if (tl.schema !== 1)
        throw new Error("schema " + tl.schema +
            " is not 1 (this build reads schema 1) -- " +
            "nothing was created");
    if (!(tl.layers instanceof Array))
        throw new Error("timeline layers is not a list -- " +
                        "nothing was created");
    var fps = amvfxTlNum(tl.fps, NaN);
    if (!isFinite(fps) || fps <= 0) {
        notes.push("fps " + tl.fps + " invalid; using 24");
        fps = 24;
    } else if (fps > 240) {
        notes.push("fps " + fps + " clamped to 240");
        fps = 240;
    }
    var frames = amvfxTlInt(tl.frames, 0);
    if (frames < 1) {
        notes.push("frames " + tl.frames + " invalid; using 1");
        frames = 1;
    }
    var width = amvfxTlInt(tl.width, 0);
    var height = amvfxTlInt(tl.height, 0);
    if (width < 4 || height < 4) {
        notes.push("size " + tl.width + "x" + tl.height +
            " missing/invalid; comp built at 1920x1080");
        width = 1920; height = 1080;
    }
    if (width > 30000 || height > 30000) {
        notes.push("size " + width + "x" + height +
            " clamped to AE's 30000px limit");
        width = Math.min(width, 30000);
        height = Math.min(height, 30000);
    }
    var kinds = {source: 1, pass: 1, relight: 1, effect: 1,
                 overlay: 1, light: 1, adjustment: 1};
    var layers = [], i, raw, spec;
    for (i = 0; i < tl.layers.length; i++) {
        raw = tl.layers[i];
        if (!raw || typeof raw !== "object") {
            notes.push("layer " + (i + 1) +
                " is not an object; skipped");
            continue;
        }
        spec = {};
        for (var key in raw)
            if (raw.hasOwnProperty(key)) spec[key] = raw[key];
        spec.name = String(raw.name || raw.id ||
                           ("layer " + (i + 1)));
        if (!kinds[raw.kind]) {
            notes.push(spec.name + ": kind '" + raw.kind +
                "' unknown; skipped");
            continue;
        }
        spec._frames = frames;
        spec._start = amvfxTlInt(raw.start_frame, 0);
        spec._in = amvfxTlInt(raw.in_frame, 0);
        spec._duration = amvfxTlInt(raw.duration_frames, 0);
        if (spec._start < 0) {
            notes.push(spec.name + ": start_frame " +
                spec._start + " clamped to 0");
            spec._start = 0;
        }
        if (spec._in < 0) {
            notes.push(spec.name + ": in_frame " + spec._in +
                " clamped to 0");
            spec._in = 0;
        }
        if (spec._start >= frames) {
            notes.push(spec.name + ": starts at frame " +
                spec._start + ", at/past the " + frames +
                "-frame timeline end; skipped");
            continue;
        }
        if (spec._duration < 1) {
            notes.push(spec.name + ": duration_frames " +
                raw.duration_frames + " invalid; using 1");
            spec._duration = 1;
        }
        if (spec._start + spec._duration > frames) {
            notes.push(spec.name + ": runs to frame " +
                (spec._start + spec._duration) +
                ", past the " + frames + "-frame end; " +
                "trimmed to the timeline end");
            spec._duration = frames - spec._start;
        }
        layers.push(spec);
    }
    var cuts = [], seenCut = {};
    if (tl.scene_cuts instanceof Array)
        for (i = 0; i < tl.scene_cuts.length; i++) {
            var cut = amvfxTlInt(tl.scene_cuts[i], -1);
            if (cut > 0 && cut < frames && !seenCut[cut]) {
                seenCut[cut] = true;
                cuts.push(cut);
            } else if (tl.scene_cuts[i] !== 0) {
                notes.push("scene cut " + tl.scene_cuts[i] +
                    " outside 1.." + (frames - 1) +
                    " or duplicate; no marker for it");
            }
        }
    cuts.sort(function (a, b) { return a - b; });
    return {fps: fps, frames: frames, width: width,
            height: height, layers: layers, cuts: cuts};
}
function amvfxTlOverlayLayer(comp, spec, prep, probe, notes,
                             cache, jobDir) {
    var overlay = (spec.overlay &&
                   typeof spec.overlay === "object")
        ? spec.overlay : {};
    var source = String(overlay.source || "solid");
    var layer = null;
    if (source === "image") {
        var media = overlay.path || spec.media;
        if (!media) {
            notes.push(spec.name + ": image overlay has no " +
                       "path; skipped");
            return null;
        }
        var imported = amvfxTlImportMedia(
            jobDir, media, prep.fps, cache, spec.name);
        if (imported.error) {
            notes.push(spec.name + ": " + imported.error +
                       "; skipped");
            return null;
        }
        layer = comp.layers.add(imported.item);
    } else {
        var color = amvfxTlHexRgb(overlay.color, [1, 1, 1]);
        layer = comp.layers.addSolid(
            color, spec.name, prep.width, prep.height, 1,
            prep.frames / prep.fps);
        if (source === "gradient") {
            var ramp = probe["ADBE Ramp"] ||
                probe["display:gradient ramp"] ||
                probe["display:ramp"];
            var ramped = false;
            if (ramp) {
                try {
                    var fx = layer.property("ADBE Effect Parade")
                                  .addProperty(ramp.matchName);
                    fx.name = "AMVFX gradient (Ramp, " +
                              "approximated)";
                    var color2 = amvfxTlHexRgb(
                        overlay.color2, [0, 0, 0]);
                    try {
                        fx.property("Start Color").setValue(
                            [color[0], color[1], color[2], 1]);
                    } catch (e1) {}
                    try {
                        fx.property("End Color").setValue(
                            [color2[0], color2[1], color2[2],
                             1]);
                    } catch (e2) {}
                    ramped = true;
                    notes.push(spec.name + ": gradient " +
                        "approximated with the Ramp effect " +
                        "(angle " + (overlay.angle || 90) +
                        " / " + (overlay.gradient ||
                        "linear") + " not translated; tune " +
                        "in Effect Controls)");
                } catch (e3) { ramped = false; }
            }
            if (!ramped) {
                layer.name = spec.name +
                    " (gradient approximated as solid)";
                notes.push(spec.name + ": gradient Ramp " +
                    "effect not probed in app.effects; " +
                    "approximated as a solid layer");
            }
        } else if (source !== "solid") {
            notes.push(spec.name + ": overlay source '" +
                source + "' unknown; approximated as solid");
        }
    }
    /* Overlay transform (scale/x/y/rotation) where it differs
     * from the identity the timeline composite uses. */
    try {
        var transform = layer.property("ADBE Transform Group");
        var scale = amvfxTlNum(overlay.scale, 1);
        if (scale !== 1)
            transform.property("ADBE Scale").setValue(
                [scale * 100, scale * 100]);
        var ox = amvfxTlNum(overlay.x, 0.5);
        var oy = amvfxTlNum(overlay.y, 0.5);
        if (ox !== 0.5 || oy !== 0.5)
            transform.property("ADBE Position").setValue(
                [ox * prep.width, oy * prep.height]);
        var rotation = amvfxTlNum(overlay.rotation, 0);
        if (rotation)
            transform.property("ADBE Rotate Z")
                     .setValue(rotation);
    } catch (e4) {
        notes.push(spec.name + ": overlay transform could " +
            "not be set (" + e4.toString() + ")");
    }
    return layer;
}
/* Build the comp. Returns {comp, compName, created, skipped,
 * notes}. One undo group wraps the whole build. */
function amvfxBuildTimeline(tl, opts) {
    opts = opts || {};
    var notes = [], skipped = [];
    var prep = amvfxTlPrepare(tl, notes);
    var jobDir = String(tl.job_dir || "");
    var baseName = String(tl.name || "timeline")
        .replace(/[^\w\- ]+/g, "_")
        .replace(/^\s+|\s+$/g, "") || "timeline";
    var compName = (baseName.indexOf("AMVFX_") === 0
        ? baseName : "AMVFX_" + baseName) + "_Timeline";
    var probe = amvfxTlProbeEffects();
    var cache = {}, created = 0, lightSpecs = [];
    app.beginUndoGroup("AMVFX: build timeline comp");
    try {
        var comp = app.project.items.addComp(
            compName, prep.width, prep.height, 1,
            Math.max(prep.frames / prep.fps, 1 / prep.fps),
            prep.fps);
        var i, spec, layer, imported;
        /* Bottom-to-top: each layers.add lands on top, so the
         * AE stack matches the timeline order. Light layers
         * are collected and built by the rig builder after
         * (it replaces the rig as a unit); they land on top
         * and that is named in the notes. */
        for (i = 0; i < prep.layers.length; i++) {
            spec = prep.layers[i];
            layer = null;
            if (spec.kind === "light") {
                lightSpecs.push(spec);
                continue;
            } else if (spec.kind === "overlay") {
                layer = amvfxTlOverlayLayer(
                    comp, spec, prep, probe, notes, cache,
                    jobDir);
            } else if (spec.kind === "adjustment" ||
                       spec.kind === "effect") {
                layer = comp.layers.addSolid(
                    [1, 1, 1], spec.name, prep.width,
                    prep.height, 1, prep.frames / prep.fps);
                try { layer.adjustmentLayer = true; }
                catch (e1) {
                    notes.push(spec.name + ": adjustmentLayer " +
                        "could not be set (" + e1.toString() +
                        "); layer is a plain solid");
                }
                if (!(spec.effects instanceof Array) ||
                        !spec.effects.length)
                    notes.push(spec.name + ": adjustment " +
                        "layer carries no effects; added empty " +
                        "for you to build on");
            } else if (spec.kind === "relight" && !spec.media) {
                var settings = spec.relight_settings ||
                    tl.relight_settings || {};
                if (opts.addControls) {
                    layer = opts.addControls(comp, settings);
                    layer.name = spec.name +
                        " (relight record only — re-render " +
                        "to change)";
                } else {
                    layer = comp.layers.addNull(
                        prep.frames / prep.fps);
                    layer.name = spec.name +
                        " (relight record only — re-render " +
                        "to change)";
                    notes.push(spec.name + ": relight record " +
                        "null without control sliders (no " +
                        "controls builder in this host)");
                }
                try {
                    layer.comment = "AMVFX relight record: " +
                        "settings live in the timeline " +
                        "document; re-render in Relight " +
                        "Studio to change the look.";
                } catch (e2) {}
            } else {
                if (!spec.media) {
                    notes.push(spec.name + ": " + spec.kind +
                        " layer has no media; skipped");
                    skipped.push(spec.name);
                    continue;
                }
                imported = amvfxTlImportMedia(
                    jobDir, spec.media, prep.fps, cache,
                    spec.pass || spec.name);
                if (imported.error) {
                    notes.push(spec.name + ": " +
                        imported.error + "; skipped");
                    skipped.push(spec.name);
                    continue;
                }
                layer = comp.layers.add(imported.item);
                if (spec.kind === "relight")
                    notes.push(spec.name + ": relight media " +
                        "imported as rendered frames; the " +
                        "record of its settings stays in the " +
                        "timeline document");
            }
            if (!layer) { skipped.push(spec.name); continue; }
            if (spec.kind !== "relight" || spec.media)
                layer.name = spec.name;
            amvfxTlSetCommon(layer, spec, prep.fps, notes);
            amvfxTlApplyLayerFx(layer, spec, probe, notes);
            created++;
        }
        if (lightSpecs.length) {
            var lights = [], timedSpecs = [], li;
            for (li = 0; li < lightSpecs.length; li++) {
                var payload = lightSpecs[li].light;
                if (payload && typeof payload === "object") {
                    lights.push(payload);
                    timedSpecs.push(lightSpecs[li]);
                }
                else {
                    notes.push(lightSpecs[li].name +
                        ": light layer has no light payload; " +
                        "skipped");
                    skipped.push(lightSpecs[li].name);
                }
            }
            if (lights.length && opts.buildRig) {
                var rigSettings = {lights: lights};
                var ambient = tl.ambient || {};
                if (amvfxTlNum(ambient.intensity, 0) > 0) {
                    rigSettings.ambient_intensity =
                        ambient.intensity;
                    rigSettings.ambient_color = ambient.color;
                }
                var before = [], bi;
                for (bi = 1; bi <= comp.numLayers; bi++)
                    before.push(comp.layer(bi));
                var built = opts.buildRig(
                    comp, rigSettings, null);
                /* Rig adds last-to-first, so scanning
                 * top-down yields settings order; apply each
                 * light layer's timing/enabled/guide. */
                var rigLayers = [];
                for (bi = 1; bi <= comp.numLayers; bi++) {
                    var cand = comp.layer(bi), seen = false, bj;
                    for (bj = 0; bj < before.length; bj++)
                        if (before[bj] === cand) seen = true;
                    if (!seen) rigLayers.push(cand);
                }
                for (li = 0; li < timedSpecs.length &&
                        li < rigLayers.length; li++) {
                    amvfxTlSetTiming(rigLayers[li],
                        timedSpecs[li], prep.fps, notes);
                    try {
                        rigLayers[li].enabled =
                            timedSpecs[li].enabled !== false;
                        rigLayers[li].guideLayer =
                            timedSpecs[li].guide === true;
                    } catch (e3) {}
                    created++;
                }
                notes.push("light layer(s) built by the " +
                    "relight rig builder (" +
                    (built && built.names
                        ? built.names.join(", ") : lights.length) +
                    ") and stacked on top; AE lights mirror " +
                    "the timeline for 3D work, re-rendering " +
                    "changes the AMVFX look");
            } else if (lights.length) {
                notes.push(lightSpecs.length + " light " +
                    "layer(s) skipped: no rig builder in " +
                    "this host");
                for (li = 0; li < lightSpecs.length; li++)
                    skipped.push(lightSpecs[li].name);
            }
        }
        if (prep.cuts.length) {
            var marked = 0;
            for (i = 0; i < prep.cuts.length; i++) {
                try {
                    comp.markerProperty.setValueAtTime(
                        prep.cuts[i] / prep.fps,
                        new MarkerValue("Scene cut frame " +
                                        prep.cuts[i]));
                    marked++;
                } catch (e4) {
                    notes.push("marker at scene cut frame " +
                        prep.cuts[i] + " failed: " +
                        e4.toString());
                }
            }
            if (marked)
                notes.push(marked + " scene-cut marker(s) " +
                           "placed");
        }
        if (tl.missing instanceof Array && tl.missing.length) {
            var missingNames = [];
            for (i = 0; i < tl.missing.length; i++)
                if (tl.missing[i] && tl.missing[i].pass)
                    missingNames.push(tl.missing[i].pass);
            if (missingNames.length)
                notes.push("timeline records missing pass(es): " +
                    missingNames.join(", ") +
                    " (guide layers for them have no media)");
        }
        comp.openInViewer();
        app.endUndoGroup();
        return {comp: comp, compName: compName,
                created: created, skipped: skipped,
                notes: notes};
    } catch (e) {
        try { app.endUndoGroup(); } catch (e5) {}
        throw e;
    }
}
/* AMVFX_TIMELINE_CORE_END */

function amvfxBuildTimelineJson(json) {
    try {
        var arg = amvfxParse(json);
        var tl = arg.timeline || arg;
        var built = amvfxBuildTimeline(tl, {
            buildRig: amvfxBuildRelightRig,
            addControls: amvfxRelightControls});
        var status = "Built timeline comp \u201c" +
            built.compName + "\u201d: " + built.created +
            " layer(s) created" +
            (built.skipped.length
                ? ", " + built.skipped.length + " skipped (" +
                  built.skipped.join(", ") + ")" : "") + ".";
        if (built.notes.length)
            status += " Notes: " + built.notes.join("; ") + ".";
        return "OK:" + status;
    } catch (e) {
        return amvfxErr(e, "Build timeline comp failed");
    }
}

function amvfxJsonStringify(value) {
    if (value === null || value === undefined) return "null";
    if (typeof value === "number")
        return isFinite(value) ? String(value) : "null";
    if (typeof value === "boolean") return value ? "true" : "false";
    if (typeof value === "string")
        return '"' + amvfxEsc(value)
            .replace(/[\u0000-\u001f]/g, " ") + '"';
    var parts = [], i;
    if (value instanceof Array) {
        for (i = 0; i < value.length; i++)
            parts.push(amvfxJsonStringify(value[i]));
        return "[" + parts.join(",") + "]";
    }
    for (var key in value)
        if (value.hasOwnProperty(key))
            parts.push(amvfxJsonStringify(key) + ":" +
                       amvfxJsonStringify(value[key]));
    return "{" + parts.join(",") + "}";
}
function amvfxReadCompLightsJson(json) {
    try {
        var arg = amvfxParse(json);
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem))
            return "ERROR:Open a composition with light layers " +
                   "first -- Read comp lights scans the active " +
                   "comp. Relight settings were not changed.";
        var scanned = amvfxScanCompLights(comp);
        var result = amvfxAeLightsToSettings(
            scanned, comp.width, comp.height, arg.settings || {});
        if (result.error) return "ERROR:" + result.error;
        return "OK:" + amvfxJsonStringify({
            comp: comp.name, count: result.count,
            settings: result.settings, notes: result.notes});
    } catch (e) { return amvfxErr(e, "Read comp lights failed"); }
}
function amvfxBuildRelightRigJson(json) {
    try {
        var arg = amvfxParse(json);
        var comp = app.project.activeItem;
        if (!(comp instanceof CompItem))
            return "ERROR:Open a composition first -- Build rig " +
                   "adds the AE light layers to the active comp. " +
                   "Nothing was created.";
        if (!arg.settings || !(arg.settings.lights instanceof Array) ||
                !arg.settings.lights.length)
            return "ERROR:No relight lights to build a rig from " +
                   "-- set up lights in Relight Studio first. " +
                   "Nothing was created.";
        app.beginUndoGroup("AMVFX: build relight rig");
        try {
            var built = amvfxBuildRelightRig(
                comp, arg.settings, amvfxRelightControls);
            app.endUndoGroup();
            return "OK:Built relight rig in " + comp.name + ": " +
                   built.names.join(", ") +
                   " + controls null (record only)" +
                   (built.replaced
                       ? " (replaced " + built.replaced +
                         " previous AMVFX rig layer(s))"
                       : "") +
                   ". AE lights mirror the panel for AE 3D work; " +
                   "Read comp lights syncs edits back, and " +
                   "re-rendering changes the AMVFX look.";
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Build relight rig failed"); }
}
function amvfxImportFolderJson(json) {
    try {
        var arg = amvfxParse(json);
        app.beginUndoGroup("AMVFX: import passes");
        try {
            var comp = amvfxBuildPassComp(arg.jobDir, "");
            app.endUndoGroup();
            return "OK:" + comp.name + amvfxMissingSuffix() +
                   AMVFX_LAST_FPS_NOTE;
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Import passes failed"); }
}

/* Z-Stack comp: import the engine's depth-sliced RGBA layer
 * sequences (zstack/layer_NN, 00 nearest) as 3D layers at the
 * manifest ae_z positions + a camera, so camera moves parallax
 * and AE lights can sit between bands. Engine export first
 * (python -m amvfx zstack JOB); missing export names the fix. */
function amvfxBuildZStackJson(json) {
    try {
        var arg = amvfxParse(json);
        var meta = amvfxReadJsonFile(arg.jobDir + "/zstack",
                                     "zstack.json");
        if (!meta || meta.kind !== "amvfx-zstack" ||
                !(meta.bands && meta.bands.length))
            return "ERROR:No Z-Stack export in " + arg.jobDir +
                "/zstack -- run the panel's Z-Stack export (or " +
                "python -m amvfx zstack) first. Nothing created.";
        app.beginUndoGroup("AMVFX: Z-Stack comp");
        try {
            var items = [], i, band, dir, files;
            for (i = 0; i < meta.bands.length; i++) {
                band = meta.bands[i];
                dir = new Folder(arg.jobDir + "/zstack/" +
                                 band.folder);
                files = dir.exists ? amvfxSortedPngs(dir) : [];
                if (!files.length)
                    throw new Error("Z-Stack band " + band.folder +
                                    " has no frames");
                var item = amvfxImportFile(
                    files[0], files.length > 1,
                    "AMVFX_ZStack_" + band.folder, null);
                if (meta.fps > 0 && item.mainSource) {
                    try { item.mainSource.conformFrameRate =
                              meta.fps; } catch (e2) {}
                }
                items.push(item);
            }
            var w = items[0].width, h = items[0].height;
            var dur = Math.max(meta.frames || 1, 1) /
                      (meta.fps > 0 ? meta.fps : 24);
            var comp = app.project.items.addComp(
                amvfxCompNameFromJob(arg.jobDir) + "_ZStack",
                w, h, 1, dur, meta.fps > 0 ? meta.fps : 24);
            /* Farthest first so nearest ends on top. */
            for (i = items.length - 1; i >= 0; i--) {
                var layer = comp.layers.add(items[i]);
                layer.threeDLayer = true;
                layer.property("Position").setValue(
                    [w / 2, h / 2, meta.bands[i].ae_z || 0]);
                layer.name = "ZStack_" + meta.bands[i].folder +
                    (i === 0 ? " (nearest)" : "");
            }
            var cam = comp.layers.addCamera("AMVFX Camera",
                                            [w / 2, h / 2]);
            cam.property("Position").setValue(
                [w / 2, h / 2, -Math.max(w, h) * 1.2]);
            comp.openInViewer();
            app.endUndoGroup();
            return "OK:Z-Stack comp " + comp.name + " built: " +
                items.length + " depth bands as 3D layers + camera" +
                " (move the camera for parallax; lights between" +
                " bands relight that depth slice)";
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Z-Stack comp failed"); }
}
/* Z-Stack v2 (Phase 6, WIP - experimental, may not work yet):
 * clean plate (far 3D layer) + depth bands + character (near 3D
 * layer, source matted by alpha) + camera + rig lights.
 * HONEST LIMIT: After Effects cannot displace a plate into a
 * true mesh; this is layered 3D parallax, not mesh geometry.
 * The real mesh/Cycles route is the Blender build.  Needs the
 * depth-mesh export (python -m amvfx depth-mesh JOB) and,
 * for bands, the zstack export; missing pieces are named. */
function amvfxBuildZStackV2Json(json) {
    try {
        var arg = amvfxParse(json);
        var meta = amvfxReadJsonFile(
            arg.jobDir + "/depth_mesh_export", "depth_mesh.json");
        if (!meta || meta.kind !== "amvfx-depth-mesh")
            return "ERROR:No depth-mesh export in " + arg.jobDir +
                "/depth_mesh_export -- run the panel's Z-Stack v2 " +
                "export (or python -m amvfx depth-mesh) first. " +
                "Nothing created.";
        var bands = amvfxReadJsonFile(arg.jobDir + "/zstack",
                                      "zstack.json");
        var notes = [];
        if (!bands || bands.kind !== "amvfx-zstack")
            notes.push("no zstack bands (clean plate + character " +
                       "only; run Z-Stack export for bands)");
        app.beginUndoGroup("AMVFX: Z-Stack v2 comp (WIP)");
        try {
            var w = meta.width, h = meta.height;
            var fps = meta.fps > 0 ? meta.fps : 24;
            var dur = Math.max(meta.frames || 1, 1) / fps;
            var comp = app.project.items.addComp(
                amvfxCompNameFromJob(arg.jobDir) + "_ZStackV2_WIP",
                w, h, 1, dur, fps);
            function addLayer(item, name, z) {
                var layer = comp.layers.add(item);
                layer.threeDLayer = true;
                layer.property("Position").setValue(
                    [w / 2, h / 2, z]);
                layer.name = name;
                return layer;
            }
            /* Clean plate sequence when exported, else hero still. */
            var plateDir = new Folder(
                arg.jobDir + "/clean_plate_export/clean_plate");
            var plateFiles = plateDir.exists
                ? amvfxSortedPngs(plateDir) : [];
            var plateItem;
            if (plateFiles.length) {
                plateItem = amvfxImportFile(
                    plateFiles[0], plateFiles.length > 1,
                    "AMVFX_CleanPlate", null);
            } else {
                plateItem = amvfxImportFile(
                    new File(arg.jobDir +
                             "/depth_mesh_export/clean_plate.png"),
                    false, "AMVFX_CleanPlateHero", null);
                notes.push("clean plate is the hero still " +
                           "(export clean plate for a sequence)");
            }
            addLayer(plateItem, "CleanPlate_BG (far)", 600);
            var bandCount = 0;
            if (bands && bands.bands) {
                for (var i = bands.bands.length - 1; i >= 0; i--) {
                    var dir = new Folder(arg.jobDir + "/zstack/" +
                                         bands.bands[i].folder);
                    var files = dir.exists
                        ? amvfxSortedPngs(dir) : [];
                    if (!files.length) continue;
                    var item = amvfxImportFile(
                        files[0], files.length > 1,
                        "AMVFX_ZStackV2_" + bands.bands[i].folder,
                        null);
                    addLayer(item, "Band_" + bands.bands[i].folder,
                             bands.bands[i].ae_z || 0);
                    bandCount++;
                }
            }
            /* Character: source sequence matted by alpha sequence. */
            var srcDir = new Folder(arg.jobDir + "/source");
            var alpDir = new Folder(arg.jobDir + "/alpha");
            var srcFiles = srcDir.exists
                ? amvfxSortedPngs(srcDir) : [];
            var alpFiles = alpDir.exists
                ? amvfxSortedPngs(alpDir) : [];
            if (srcFiles.length && alpFiles.length) {
                var alphaItem = amvfxImportFile(
                    alpFiles[0], alpFiles.length > 1,
                    "AMVFX_AlphaMatte", null);
                var matte = addLayer(alphaItem, "AlphaMatte", -60);
                matte.enabled = false;
                var srcItem = amvfxImportFile(
                    srcFiles[0], srcFiles.length > 1,
                    "AMVFX_CharacterSource", null);
                var character = addLayer(
                    srcItem, "Character (near)", -60);
                try {
                    character.trackMatteType =
                        TrackMatteType.LUMA;
                } catch (eMatte) {
                    notes.push("alpha track matte not set (" +
                               eMatte.toString() + ")");
                }
            } else {
                notes.push("no source/alpha sequences for the " +
                           "character layer");
            }
            var cam = comp.layers.addCamera("AMVFX Camera",
                                            [w / 2, h / 2]);
            cam.property("Position").setValue(
                [w / 2, h / 2, -Math.max(w, h) * 1.2]);
            var lightNames = [];
            var lights = meta.lights || [];
            for (var li = 0; li < lights.length; li++) {
                var spec = lights[li];
                var az = (spec.azimuth || 0) * Math.PI / 180;
                var el = (spec.elevation || 0) * Math.PI / 180;
                var lx = w / 2 + Math.sin(az) * Math.cos(el) *
                    w * 0.6;
                var ly = h / 2 - Math.sin(el) * h * 0.6;
                var lz = -Math.cos(az) * Math.cos(el) * 400;
                var light = comp.layers.addLight(
                    "AMVFX " + spec.name, [lx, ly]);
                light.property("Position").setValue([lx, ly, lz]);
                lightNames.push(spec.name);
            }
            comp.openInViewer();
            app.endUndoGroup();
            return "OK:Z-Stack v2 comp " + comp.name +
                " built (WIP - experimental, may not work yet): " +
                "clean plate + " + bandCount + " depth band(s) + " +
                "character + camera + lights [" +
                lightNames.join(", ") + "]. AE limit: layered 3D " +
                "parallax, not a true mesh (Blender build is the " +
                "mesh/Cycles route)" +
                (notes.length ? ". Notes: " + notes.join("; ")
                              : "");
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Z-Stack v2 comp failed"); }
}
function amvfxSplitScenesJson(json) {
    try {
        var arg = amvfxParse(json);
        /* Guard first, before importing anything: no cuts (or
         * no manifest) creates no comps and names why. */
        var plan = amvfxScenePlan(amvfxReadManifest(arg.jobDir));
        if (plan.error) return "ERROR:" + plan.error;
        app.beginUndoGroup("AMVFX: split scenes");
        try {
            var base = amvfxCompNameFromJob(arg.jobDir);
            var passComp = amvfxBuildPassComp(arg.jobDir, "");
            var scenes = amvfxBuildSceneComps(
                passComp, base, plan.ranges);
            if (scenes.length) scenes[0].openInViewer();
            app.endUndoGroup();
            var names = [];
            for (var i = 0; i < scenes.length; i++)
                names.push(scenes[i].name + " (frames " +
                    plan.ranges[i][0] + "-" +
                    (plan.ranges[i][1] - 1) + ")");
            return "OK:Split into " + scenes.length +
                   " scene comps: " + names.join(", ") +
                   amvfxMissingSuffix() + AMVFX_LAST_FPS_NOTE +
                   (plan.dropped
                       ? " (" + plan.dropped + " invalid/duplicate" +
                         " scene_cuts entr" +
                         (plan.dropped === 1 ? "y" : "ies") +
                         " ignored)" : "");
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Split scenes failed"); }
}
function amvfxRejoinScenesJson(json) {
    try {
        var arg = amvfxParse(json);
        var base = amvfxCompNameFromJob(arg.jobDir);
        /* Expected count from the manifest when it has cuts, so
         * a deleted scene comp is named instead of silently
         * sequencing a shorter master. Without a usable plan,
         * rejoin whatever <base>_SceneNN comps exist. */
        var plan = amvfxScenePlan(amvfxReadManifest(arg.jobDir));
        var found = amvfxFindSceneComps(
            base, plan.error ? 0 : plan.ranges.length);
        if (!found.scenes.length)
            return "ERROR:No scene comps found for " + base +
                   " (looked for " + base + "_Scene01...) -- " +
                   "run Split Scenes first. Nothing was created.";
        if (found.missing.length)
            return "ERROR:Missing scene comp(s) " +
                   found.missing.join(", ") + " -- re-run Split " +
                   "Scenes, or rename the scene comps back. " +
                   "Nothing was created.";
        app.beginUndoGroup("AMVFX: rejoin scenes");
        try {
            var master = amvfxBuildMasterComp(base, found.scenes);
            app.endUndoGroup();
            return "OK:Rejoined " + found.scenes.length +
                   " scene comps into " + master.name;
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Rejoin scenes failed"); }
}
function amvfxImportRelightJson(json) {
    try {
        var arg = amvfxParse(json);
        app.beginUndoGroup("AMVFX: relight comp");
        try {
            var comp = amvfxBuildPassComp(arg.jobDir, "_Relight");
            /* Build already stacks source on top/enabled with the
             * other passes as disabled guides; re-assert it here
             * only when a source layer exists (no-source comps
             * keep their enabled hero instead of going blank). */
            var hasSource = false;
            for (var si = 1; si <= comp.numLayers; si++)
                if (comp.layer(si).name === "AMVFX_source")
                    hasSource = true;
            if (hasSource) {
                for (var i = 1; i <= comp.numLayers; i++) {
                    var nm = comp.layer(i).name;
                    if (nm.indexOf("AMVFX_") === 0) {
                        var isSource = nm === "AMVFX_source";
                        comp.layer(i).enabled = isSource;
                        try {
                            comp.layer(i).guideLayer = !isSource;
                        } catch (e) {}
                    }
                }
            }
            amvfxRelightControls(comp, arg.settings);
            app.endUndoGroup();
            return "OK:" + comp.name + amvfxMissingSuffix() +
                   AMVFX_LAST_FPS_NOTE +
                   " (controls null is record only)";
        } catch (e) { app.endUndoGroup(); throw e; }
    } catch (e) { return amvfxErr(e, "Build relight comp failed"); }
}
function amvfxImportRelitJson(json) {
    try {
        var arg = amvfxParse(json);
        /* Optional Stage placement: arg.aboveLayerIndex +
         * arg.compName drop the relit layer directly above
         * that layer (the character) in the matching active
         * comp, copying its in/out timing with startTime
         * offset by the work-area start. Anything that does
         * not match -- no active comp, compName mismatch,
         * stale index -- keeps the existing behaviour (top
         * of the active/built comp) and says so in the
         * return note instead of failing the import. */
        var placeTarget = null, placeComp = null, placeNote = "";
        var placeName = "", placeStart = 0, placeIn = 0;
        var placeOut = 0, placeStretch = 100;
        if (arg.aboveLayerIndex !== undefined &&
                arg.aboveLayerIndex !== null) {
            var activeComp = amvfxActiveCompOrNull();
            if (!activeComp) {
                placeNote = " (aboveLayerIndex ignored: no " +
                    "active composition; relit placed as before)";
            } else if (arg.compName &&
                    String(arg.compName) !== activeComp.name) {
                placeNote = " (aboveLayerIndex ignored: active " +
                    "comp \"" + activeComp.name + "\" does " +
                    "not match compName \"" + arg.compName +
                    "\"; relit placed as before)";
            } else if (typeof arg.aboveLayerIndex !== "number" ||
                    !isFinite(arg.aboveLayerIndex) ||
                    Math.floor(arg.aboveLayerIndex) !==
                        arg.aboveLayerIndex ||
                    arg.aboveLayerIndex < 1 ||
                    arg.aboveLayerIndex > activeComp.numLayers) {
                placeNote = " (aboveLayerIndex " +
                    arg.aboveLayerIndex + " ignored: not a " +
                    "layer in comp \"" + activeComp.name +
                    "\" (1.." + activeComp.numLayers +
                    "); relit placed as before)";
            } else if (arg.aboveLayerName &&
                    String(arg.aboveLayerName) !== String(
                        activeComp.layer(
                            arg.aboveLayerIndex).name || "")) {
                /* Index alone goes stale when layers are
                 * inserted/reordered during the render; the
                 * name the panel picked must still match. */
                placeNote = " (aboveLayerIndex ignored: layer " +
                    arg.aboveLayerIndex + " is now \"" +
                    activeComp.layer(arg.aboveLayerIndex).name +
                    "\", not \"" + arg.aboveLayerName +
                    "\" — the comp changed during the render; " +
                    "relit placed as before)";
            } else {
                placeComp = activeComp;
                placeTarget = activeComp.layer(
                    arg.aboveLayerIndex);
                placeName = String(placeTarget.name || "");
                placeStart = amvfxStageNum(
                    placeTarget.startTime, 0);
                placeIn = amvfxStageNum(placeTarget.inPoint, 0);
                placeOut = amvfxStageNum(
                    placeTarget.outPoint, placeIn);
                placeStretch = amvfxStageNum(
                    placeTarget.stretch, 100) || 100;
            }
        } else if (arg.compName) {
            placeNote = " (compName given without " +
                "aboveLayerIndex; relit placed as before)";
        }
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
                             "/relit.webm", "/relit.avi"];
            for (var ri = 0; ri < relitExts.length; ri++) {
                var legacy = new File(arg.jobDir + relitExts[ri]);
                if (legacy.exists) { movie = legacy; break; }
            }
        }
        if (!files.length && !movie)
            return "ERROR:No " + (declaredName ||
                   "relit/ sequence or relit.mp4/.mov/.mkv/.webm/.avi") +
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
            var comp = placeTarget ? placeComp
                : app.project.activeItem;
            if (!(comp instanceof CompItem))
                comp = amvfxBuildPassComp(arg.jobDir, "_Relight");
            /* Host audit #4: the relit layer landed at comp
             * time 0 even when the source layer it replaces is
             * trimmed to a later in-point, so relit frame 0
             * played against the wrong source frames. Align to
             * the source layer's in-point when one is known. */
            var sourceLayer = null;
            for (var li2 = 1; li2 <= comp.numLayers; li2++)
                if (comp.layer(li2).name === "AMVFX_source")
                    sourceLayer = comp.layer(li2);
            var layer = comp.layers.add(item);
            layer.name = placeTarget
                ? "AMVFX Relit (" + placeName + ")"
                : "AMVFX Relit (all passes)";
            if (placeTarget) {
                try { layer.moveBefore(placeTarget); }
                catch (ePlace) {
                    placeNote = " (moveBefore the character " +
                        "layer failed: " + ePlace.toString() +
                        "; relit left at the top)";
                    try { layer.moveToBeginning(); } catch (ePb) {}
                }
            } else {
                layer.moveToBeginning();
            }
            var alignNote = "";
            var baseIn = (sourceLayer &&
                    isFinite(sourceLayer.inPoint) &&
                    sourceLayer.inPoint > 0)
                ? sourceLayer.inPoint : 0;
            /* Work-area alignment (v0.284.0): a work-area render
             * (frame_range.start > 0, original frame numbers
             * kept / movie trimmed) starts that many frames
             * after the source in-point, at the record fps
             * (else manifest fps -- the rate the sequence was
             * conformed to above). Invalid/missing frame_range
             * or fps keeps the source-in-point alignment. */
            var relitFps = amvfxSaneFps(record && record.fps) ||
                amvfxManifestFps(amvfxReadManifest(arg.jobDir));
            var waStart = 0;
            try {
                var fr = record && record.frame_range;
                if (fr && typeof fr.start === "number" &&
                        isFinite(fr.start) && fr.start >= 0 &&
                        Math.floor(fr.start) === fr.start &&
                        (fr.end === undefined || fr.end === null ||
                         (typeof fr.end === "number" &&
                          isFinite(fr.end) && fr.end >= fr.start)))
                    waStart = fr.start;
            } catch (eWa) { waStart = 0; }
            if (placeTarget) {
                var waOffset = (waStart > 0 && relitFps > 0)
                    ? waStart / relitFps : 0;
                try { layer.stretch = placeStretch; }
                catch (eStretch) {}
                try {
                    layer.startTime = placeStart + waOffset;
                } catch (eStart) {}
                try { layer.outPoint = placeOut; }
                catch (eOut) {}
                try { layer.inPoint = placeIn; }
                catch (eIn) {}
                alignNote = " (relit directly above layer \"" +
                    placeName + "\"; in/out copied from it (" +
                    Math.round(placeIn * 1000) / 1000 + "s.." +
                    Math.round(placeOut * 1000) / 1000 +
                    "s), startTime = its startTime " +
                    Math.round(placeStart * 1000) / 1000 + "s" +
                    (waOffset > 0
                        ? " + work-area offset " + waStart +
                          " frame(s) at " + relitFps + " fps"
                        : (waStart > 0
                            ? " (work-area offset " + waStart +
                              " frame(s) not applied: fps " +
                              "unknown)"
                            : "")) + ")";
            } else if (waStart > 0 && relitFps > 0) {
                layer.startTime = baseIn + waStart / relitFps;
                alignNote = " (relit aligned to source in-point " +
                    Math.round(baseIn * 1000) / 1000 +
                    "s + work-area offset " + waStart +
                    " frame(s) at " + relitFps + " fps)";
            } else if (baseIn > 0) {
                layer.startTime = baseIn;
                alignNote = " (relit aligned to source in-point " +
                    Math.round(baseIn * 1000) / 1000 + "s)";
            }
            amvfxRelightControls(comp, arg.settings);
            comp.openInViewer();
            app.endUndoGroup();
            return "OK:" + comp.name + alignNote + placeNote +
                   " (controls null is record only)";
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
/* Proper shell quoting (host audit #3): stripping double quotes
 * left $(...) / backticks executable inside the double-quoted
 * macOS command and %VAR% expanding inside the Windows one.
 * POSIX: single-quote, '\'' for an embedded quote — $, backtick,
 * ", \ and newline are all literal inside single quotes.
 * Windows cmd: %VAR% expands even inside double quotes and there
 * is no in-quote escape, so close the quote, caret-escape the %
 * (or ") outside quotes, and reopen: "C:\100"^%"\clip" reaches
 * the program as one argument C:\100%\clip. Trailing backslashes
 * are doubled so they cannot escape the closing quote for the
 * C runtime. Callers must NOT wrap the whole command in another
 * pair of quotes (that would put ^% back inside quotes) and use
 * cmd /v:off so !VAR! delayed expansion stays off. Newlines are
 * illegal in Windows paths and would end the cmd line: dropped. */
function q(p) {
    var s = amvfxExpand(p);
    if ($.os.indexOf("Windows") === -1)
        return "'" + s.replace(/'/g, "'\\''") + "'";
    s = s.replace(/[\r\n\0]/g, "");
    var out = "", seg = "";
    function flush() {
        var trail = seg.match(/\\+$/);
        out += '"' + seg + (trail ? trail[0] : "") + '"';
        seg = "";
    }
    for (var i = 0; i < s.length; i++) {
        var c = s.charAt(i);
        if (c === "%" || c === '"') { flush(); out += "^" + c; }
        else seg += c;
    }
    flush();
    return out;
}
function amvfxExpand(p) {
    p = String(p || "");
    if (p === "~" || p.indexOf("~/") === 0 ||
            p.indexOf("~\\") === 0)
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
        ? "cmd /v:off /c cd /d " + q(amvfxDir) + " && " + run
        : "cd " + q(amvfxDir) + " && " + run;
    return system.callSystem(cmd);
}
function amvfxGenerate(args) {
    try {
        var p = args.split("|");
        /* Profile/passes were interpolated unquoted: anything but
         * the known values is refused, never shell text. */
        if (p[3] !== "lite" && p[3] !== "gpu")
            return "ERROR:Unknown profile \"" + p[3] +
                   "\" — expected lite or gpu.";
        var chosen = String(p[4] || "").split(",");
        for (var i = 0; i < chosen.length; i++) {
            var known = false;
            for (var j = 0; j < AMVFX_PASSES.length; j++)
                if (chosen[i] === AMVFX_PASSES[j]) known = true;
            if (!known)
                return "ERROR:Unknown pass \"" + chosen[i] + "\".";
        }
        if (!chosen.length || !chosen[0])
            return "ERROR:Choose at least one pass to generate.";
        var out = amvfxOutFolder(p[2]);
        var run = q(p[1]) + " -m amvfx " + q(p[2]) + " --out " +
                  q(out.fsName) + " --profile " + p[3] +
                  " --passes " + chosen.join(",");
        var s = parseInt(p[5], 10), e = parseInt(p[6], 10);
        var trimmed = !isNaN(s) && s >= 0 && !isNaN(e);
        if (trimmed)
            run += " --start-frame " + s + " --end-frame " + e;
        var prior = new File(out.fsName + "/manifest.json");
        var priorStamp = prior.exists ? prior.modified.getTime() : 0;
        amvfxRunEngine(p[0], p[1], run);
        var manifestFile = new File(out.fsName + "/manifest.json");
        if (!manifestFile.exists)
            return "ERROR:Generation produced no manifest in " +
                   out.fsName + " — check the AMVFX install folder " +
                   "and Python path.";
        if (manifestFile.modified.getTime() > priorStamp)
            return "OK:" + out.fsName;
        /* Unchanged manifest: a resume/cache hit only if it is a
         * valid manifest for exactly this job. */
        return amvfxManifestMatchesJob(
                amvfxReadManifest(out.fsName), amvfxExpand(p[2]),
                chosen, p[3],
                trimmed ? s : -1, trimmed ? e : -1)
            ? "OK:" + out.fsName + " (resumed existing job)"
            : "ERROR:Generation wrote no new manifest in " +
              out.fsName + " and the existing one is not this " +
              "job — check the AMVFX install folder and Python path.";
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

/* ---------- Color Correction bridge (v0.266.0) ----------
 * Apply a desktop Color Correction stack / stack preset to the
 * active comp as ONE adjustment layer. Minimal honest bridge:
 * per layer a record-only opacity slider, plus the closest
 * built-in AE effect at AE DEFAULTS where a credible equivalent
 * exists (probed in app.effects, display-name fallback).
 * AMVFX parameter values, blend modes, targets (subject /
 * background) and pass-aware behaviour are NOT translated --
 * every layer's note says what happened, and the exact grade
 * still comes from Render / Export in the desktop app. */
var AMVFX_CC_EFFECT_MAP = {
    "colour.balance": [["ADBE Color Balance", "Color Balance"],
                       ["ADBE HUE SATURATION", "Hue/Saturation"]],
    "colour.exposure": [["ADBE Exposure2", "Exposure"]],
    "colour.tone": [["ADBE CurvesCustom", "Curves"]],
    "colour.lift_gamma_gain": [["ADBE CurvesCustom", "Curves"]],
    "colour.curves": [["ADBE CurvesCustom", "Curves"]],
    "colour.hue_vs": [["ADBE HUE SATURATION", "Hue/Saturation"]],
    "colour.qualifier": [["ADBE Lumetri", "Lumetri Color"]],
    "colour.split_toning": [["ADBE Tint", "Tint"]],
    "colour.look": [["ADBE Lumetri", "Lumetri Color"],
                    ["ADBE Tint", "Tint"]],
    "colour.channels": [["ADBE Channel Mixer", "Channel Mixer"]],
    "pass.levels": [["ADBE Levels2", "Levels"]],
    "pass.contrast_stretch": [["ADBE Levels2", "Levels"]],
    "pass.invert": [["ADBE Invert", "Invert"]],
    "fx.blur": [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    "fx.depth_blur": [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    "fx.diffusion": [["ADBE Gaussian Blur 2", "Gaussian Blur"]],
    "fx.detail": [["ADBE Sharpen", "Sharpen"]],
    "fx.bloom": [["ADBE Glo2", "Glow"]],
    "fx.halation": [["ADBE Glo2", "Glow"]],
    "fx.edge_glow": [["ADBE Glo2", "Glow"]],
    "fx.light_wrap": [["ADBE Glo2", "Glow"]],
    "relight.god_rays": [["ADBE Glo2", "Glow"]],
    "fx.drop_shadow": [["ADBE Drop Shadow", "Drop Shadow"]],
    "fx.vignette": [["CC Vignette", "CC Vignette"]],
    "fx.grain": [["ADBE Noise2", "Noise"],
                 ["ADBE Add Grain", "Add Grain"]],
    "fx.posterize": [["ADBE Posterize", "Posterize"]],
    "clean.denoise": [["ADBE Remove Grain", "Remove Grain"]]};
function amvfxApplyColorStackJson(json) {
    try {
        var arg = amvfxParse(json);
        var layers = arg.layers;
        if (!(layers instanceof Array) || !layers.length)
            return "ERROR:No stack layers to apply — open a " +
                   "saved stack or load a preset first.";
        var comp = app.project ? app.project.activeItem : null;
        if (!comp || !(comp instanceof CompItem))
            return "ERROR:Open a composition first — the stack " +
                   "applies as an adjustment layer in the " +
                   "active comp.";
        var name = String(arg.name || "Color stack").slice(0, 60);
        var notes = [], mapped = 0, i, layer;
        app.beginUndoGroup("AMVFX: apply color stack");
        try {
            var adj = comp.layers.addSolid([0, 0, 0],
                "AMVFX Color — " + name +
                " (record only — values not translated)",
                comp.width, comp.height, comp.pixelAspect,
                comp.duration);
            adj.adjustmentLayer = true;
            try { adj.moveToBeginning(); } catch (e0) {}
            adj.label = 9;
            var probe = amvfxTlProbeEffects();
            var parade = adj.property("ADBE Effect Parade");
            var count = Math.min(layers.length, 64);
            for (i = 0; i < count; i++) {
                layer = layers[i] || {};
                var lname = String(layer.name ||
                    layer.effect_id || ("layer " + (i + 1)))
                    .slice(0, 48);
                var opacity = parseFloat(layer.opacity);
                if (!isFinite(opacity)) opacity = 1;
                opacity = Math.max(0, Math.min(1, opacity));
                try {
                    var ctl = parade.addProperty(
                        "ADBE Slider Control");
                    ctl.name = (i + 1) + ". " + lname +
                        " opacity % (record only)";
                    ctl.property(1).setValue(
                        Math.round(opacity * 100));
                } catch (e1) {
                    notes.push(lname + ": record slider failed (" +
                               e1.toString() + ")");
                }
                var candidates =
                    AMVFX_CC_EFFECT_MAP[String(layer.effect_id)];
                if (!candidates) {
                    notes.push(lname + " (" + layer.effect_id +
                        "): no built-in AE equivalent mapped; " +
                        "record slider only");
                    continue;
                }
                var hit = null, c;
                for (c = 0; c < candidates.length && !hit; c++)
                    hit = probe[candidates[c][0]] ||
                        probe["display:" +
                              candidates[c][1].toLowerCase()];
                if (!hit) {
                    notes.push(lname + ": maps to " +
                        candidates[0][1] + " but that effect " +
                        "was not found in app.effects; " +
                        "record slider only");
                    continue;
                }
                try {
                    var fx = parade.addProperty(hit.matchName);
                    fx.name = "AMVFX " + (i + 1) + ". " + lname +
                        " (" + hit.displayName +
                        ", defaults — tune in Effect Controls)";
                    try {
                        fx.enabled = layer.enabled !== false;
                    } catch (e2) {}
                    mapped++;
                    if (layer.blend && layer.blend !== "normal")
                        notes.push(lname + ": blend '" +
                            layer.blend + "' not translated");
                    if (layer.target && layer.target !== "frame")
                        notes.push(lname + ": target '" +
                            layer.target + "' is pass-aware in " +
                            "AMVFX; the AE effect grades the " +
                            "whole frame");
                } catch (e3) {
                    notes.push(lname + ": adding " +
                        hit.displayName + " failed (" +
                        e3.toString() + "); record slider only");
                }
            }
            try {
                adj.comment = "AMVFX Color Correction stack: " +
                    name + " | source: " +
                    String(arg.source || "") + " | " + count +
                    " layer(s), " + mapped +
                    " mapped to AE effects at defaults. " +
                    "Parameter values are record-only; render " +
                    "in the desktop Color Correction tab for " +
                    "the exact grade.";
            } catch (e4) {}
            app.endUndoGroup();
        } catch (e) { app.endUndoGroup(); throw e; }
        var status = "Applied “" + name + "” as an adjustment " +
            "layer in “" + comp.name + "”: " + count +
            " layer(s) recorded, " + mapped +
            " mapped to built-in AE effects at defaults " +
            "(values not translated — tune in Effect " +
            "Controls, or Render / Export in AMVFX for the " +
            "exact grade).";
        if (notes.length)
            status += " Notes: " + notes.join("; ") + ".";
        return "OK:" + status;
    } catch (e) {
        return amvfxErr(e, "Apply color stack failed");
    }
}
