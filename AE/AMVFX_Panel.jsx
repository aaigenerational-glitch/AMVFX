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
 *      and builds a comp with the source plate on top and enabled and
 *      every other pass below it as a disabled guide layer.
 *   3. Anime Relight: presets + per-light settings shading with ALL
 *      passes (normal/basecolor/roughness/metallic/specular/ao/alpha/
 *      depth - not depth alone); builds a comp with a record-only
 *      controls null (its sliders drive nothing - re-render to
 *      change the look),
 *      or renders the relit sequence via `python -m amvfx relight`
 *      and imports it. Settings JSON is shared with the app.
 */
(function (thisObj) {
    var PASSES = ["source", "alpha", "depth", "normal", "basecolor",
                  "roughness", "metallic", "specular", "ao"];
    var isWin = ($.os.indexOf("Windows") !== -1);

    // Quote a path for the shell command (see q below): stripping
    // double quotes left $(...) executable on macOS and %VAR%
    // expanding on Windows (host audit #3).
    // Expand a leading ~/ ourselves: q() quotes the path for the
    // shell, and a quoted tilde never expands in sh/zsh
    // -- the macOS defaults ("~/AMVFX", "~/AMVFX/.venv/bin/python")
    // failed every Generate/Relight out of the box, as did any
    // ~/ path the user typed. CEP panel already expands home.
    function expandHome(p) {
        p = String(p);
        if (p === "~" || p.indexOf("~/") === 0 ||
                p.indexOf("~\\") === 0)
            return Folder("~").fsName + p.slice(1);
        return p;
    }
    /* Proper shell quoting: POSIX single-quote ('\'' for an
     * embedded quote; $, backtick, ", \ and newline are literal
     * inside single quotes). Windows cmd expands %VAR% even
     * inside double quotes with no in-quote escape, so close the
     * quote, caret-escape the % (or ") outside quotes, and
     * reopen: "C:\100"^%"\clip" is one argument C:\100%\clip.
     * Trailing backslashes are doubled so they cannot escape
     * the closing quote for the C runtime. Callers must NOT wrap
     * the whole command in another pair of quotes (that puts ^%
     * back inside quotes) and use cmd /v:off so !VAR! delayed
     * expansion stays off. Newlines are illegal in Windows paths
     * and would end the cmd line: dropped. */
    function q(p) {
        var s = expandHome(p);
        if (!isWin)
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

    // Comp name for a built pass comp: "AMVFX_<source-stem>", e.g.
    // source "shot01.mp4" -> "AMVFX_shot01". (Was "AMVFX_" + the first
    // imported layer's name, which produced "AMVFX_AMVFX_source".)
    // Effective playback rate of a job manifest: exports.fps
    // (v0.185.0+), else the request fingerprint's export_fps
    // (pre-v0.185.0 jobs recorded the SOURCE rate in manifest.fps
    // while encoding pass movies at the export rate), else
    // manifest.fps. 0 = unknown. Mirrors amvfxManifestFps in the
    // CEP host and pipeline.manifest_fps.
    /* Host audit #4: parseFloat trusted anything positive (a
     * manifest fps of 1e9/Infinity/"24junk" built a comp at that
     * rate). Mirror pipeline.manifest_fps + the CEP host: finite
     * numbers only, capped at 240, invalid candidates fall
     * through to the next named source; the status line names
     * the fallback used when no candidate is sane. */
    function amvfxSaneFps(value) {
        if (typeof value !== "number" || !isFinite(value) ||
                value <= 0) return 0;
        return Math.min(value, 240);
    }
    function amvfxFpsInfo(manifest) {
        if (!manifest)
            return {fps: 0, source: "fallback", capped: false};
        var candidates = [
            [(manifest.exports || {}).fps, "exports.fps"],
            [(manifest.request || {}).export_fps,
             "request.export_fps"],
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
    function amvfxFpsNote(manifest, fallbackFps) {
        var info = amvfxFpsInfo(manifest);
        if (info.capped)
            return " (manifest fps capped at 240 fps; source: " +
                   info.source + ")";
        if (!info.fps)
            return " (fps fallback: " + fallbackFps +
                   " fps from the first imported pass; manifest " +
                   "fps missing/invalid)";
        if (info.source !== "exports.fps")
            return " (fps fallback: " + info.fps + " fps from " +
                   info.source + ")";
        return "";
    }
    /* Sequence files are frame_<number>.<ext> ONLY: any *.png
     * in a pass folder (contact sheet/preview/stray) used to
     * count as a frame, and lexicographic sort put frame_10000
     * before frame_9999. Natural numeric-run sort fixes both. */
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
    function amvfxLightXY(comp, azimuth, elevation) {
        var az = parseFloat(azimuth), el = parseFloat(elevation);
        if (!isFinite(az)) az = 0;
        if (!isFinite(el)) el = 0;
        var w = (comp && comp.width) || 1920;
        var h = (comp && comp.height) || 1080;
        return [w * (0.5 + 0.42 * Math.sin(az * Math.PI / 180)),
                h * (0.5 - 0.42 * Math.sin(el * Math.PI / 180))];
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
    /* ---------- split / rejoin scenes (manifest scene_cuts) ----
     * Mirrors the CEP host: Split builds one comp per shot
     * (<base>_Scene01...) with every pass layer copied from the
     * pass comp and trimmed/shifted to that shot's frames;
     * Rejoin sequences them into <base>_Master. The no-cuts
     * guard runs before any import and creates nothing. */
    function amvfxScenePlan(manifest) {
        if (!manifest)
            return {error: "No manifest.json in the passes " +
                "folder -- Split Scenes needs the manifest's " +
                "scene_cuts; generate passes first. Nothing " +
                "was created."};
        var frames = manifest.frames;
        if (typeof frames !== "number" || !isFinite(frames) ||
                frames < 2 || Math.floor(frames) !== frames)
            return {error: "Manifest has no usable frame count " +
                "(frames=" + frames + ") -- Split Scenes " +
                "cannot bound the scene ranges. Regenerate " +
                "the job. Nothing was created."};
        var raw = manifest.scene_cuts, cuts = [], dropped = 0;
        if (raw instanceof Array) {
            for (var i = 0; i < raw.length; i++) {
                var c = raw[i];
                if (typeof c === "number" && isFinite(c) &&
                        Math.floor(c) === c && c >= 1 &&
                        c < frames) {
                    var seen = false;
                    for (var j = 0; j < cuts.length; j++)
                        if (cuts[j] === c) seen = true;
                    if (!seen) cuts.push(c); else dropped++;
                } else dropped++;
            }
        }
        if (!cuts.length)
            return {error: "No scene cuts in this job's " +
                "manifest (scene_cuts is empty or invalid) -- " +
                "there is only one shot, so there is nothing " +
                "to split. Generate a clip with a hard cut " +
                "first. Nothing was created."};
        cuts.sort(function (a, b) { return a - b; });
        var bounds = [0].concat(cuts, [frames]), ranges = [];
        for (var r = 0; r + 1 < bounds.length; r++)
            ranges.push([bounds[r], bounds[r + 1]]);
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
        var total = expected || maxIndex, scenes = [],
            missing = [];
        for (var n = 1; n <= total; n++) {
            if (byIndex[n]) scenes.push(byIndex[n]);
            else missing.push(
                amvfxSceneCompName(base, n - 1, total));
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
            first.pixelAspect || 1,
            Math.max(totalDur, 1 / fps), fps);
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

/* Export-pieces manifest -> amvfx-timeline (Phase 5). Mirrors
 * amvfx/host_layout.pieces_to_timeline; ES3, no host calls. */
function amvfxPiecesToTimeline(manifest, exportDir) {
    if (!manifest || manifest.kind !== "amvfx-export-pieces")
        throw new Error("manifest.json is not an AMVFX " +
            "export-pieces manifest; run Export layers from " +
            "the desktop Workspace first");
    var pieces = [], i, pc;
    var all = manifest.pieces || [];
    for (i = 0; i < all.length; i++)
        if (all[i] && all[i].path) pieces.push(all[i]);
    if (!pieces.length)
        throw new Error("export manifest lists no pieces");
    var chainKinds = {source: 1, pass: 1, relight: 1,
                      overlay: 1, light: 1, stage: 1};
    var chainGroups = {layers: 1, overlays: 1, relit: 1,
                       stage: 1};
    var blends = {normal: 1, multiply: 1, screen: 1,
        overlay: 1, add: 1, subtract: 1, divide: 1,
        soft_light: 1, hard_light: 1, color_dodge: 1,
        color_burn: 1, linear_dodge: 1, darken: 1,
        lighten: 1, difference: 1};
    var chain = [];
    for (i = 0; i < pieces.length; i++)
        if (chainKinds[pieces[i].kind] &&
            chainGroups[pieces[i].group]) chain.push(pieces[i]);
    if (!chain.length) {
        var base = pieces[0];
        for (i = 0; i < pieces.length; i++)
            if (pieces[i].kind === "composite") {
                base = pieces[i]; break; }
        chain = [base];
    }
    function inChain(pc2) {
        for (var j = 0; j < chain.length; j++)
            if (chain[j] === pc2) return true;
        return false;
    }
    var rng = manifest.frame_range || {};
    var frameStart = Math.floor(Number(rng.start) || 0);
    var frameEnd = Math.floor(Number(rng.end));
    if (!isFinite(frameEnd)) {
        var count = 1;
        for (i = 0; i < pieces.length; i++)
            count = Math.max(count,
                             Number(pieces[i].frames) || 0);
        frameEnd = frameStart + count - 1;
    }
    if (frameEnd < frameStart) frameEnd = frameStart;
    var warnings = (manifest.warnings || []).slice(0);
    var skipped = manifest.skipped || [];
    for (i = 0; i < skipped.length; i++)
        if (skipped[i]) warnings.push("skipped " +
            skipped[i].piece + ": " + skipped[i].reason);
    if (manifest.audio && manifest.audio.note)
        warnings.push(String(manifest.audio.note));
    var ordered = [];
    for (i = 0; i < pieces.length; i++)
        if (!inChain(pieces[i])) ordered.push(pieces[i]);
    for (i = 0; i < chain.length; i++) ordered.push(chain[i]);
    var used = {}, layers = [];
    for (i = 0; i < ordered.length; i++) {
        pc = ordered[i];
        var pid = String(pc.id || "piece"), lid = pid, n = 2;
        while (used[lid]) { lid = pid + "-" + n; n++; }
        used[lid] = 1;
        var media = String(pc.path).replace(/\\/g, "/");
        var parts = media.split("/"), stack = [],
            escape = false, j;
        for (j = 0; j < parts.length; j++) {
            if (parts[j] === "..") {
                if (stack.length) stack.pop();
                else escape = true;
            } else if (parts[j] && parts[j] !== ".")
                stack.push(parts[j]);
        }
        if (escape || media.charAt(0) === "/" ||
            /^[A-Za-z]:\//.test(media)) {
            warnings.push(pid + ": piece path '" + pc.path +
                "' escapes the export folder; skipped");
            continue;
        }
        if (media.slice(-15) === "/frame_%04d.png")
            media = media.slice(0, -15);
        var chainPiece = inChain(pc);
        var winStart = frameStart, winEnd = frameEnd + 1;
        if (chainGroups[pc.group] && pc.group !== "stage" &&
            Number(pc.duration_frames) > 0) {
            winStart = Math.max(frameStart, Math.floor(
                Number(pc.start_frame) || 0));
            winEnd = Math.min(frameEnd + 1, Math.floor(
                Number(pc.start_frame) || 0) + Math.floor(
                Number(pc.duration_frames)));
        }
        if (winEnd <= winStart) {
            winStart = frameStart; winEnd = frameEnd + 1;
            chainPiece = false;
            warnings.push(pid + ": layer window lies " +
                "outside the export range; guide layer");
        }
        var blend = String(pc.blend || "normal");
        if (!blends[blend]) {
            warnings.push(pid + ": unknown blend '" + blend +
                          "'; normal");
            blend = "normal";
        }
        var opacity = Number(pc.opacity);
        if (!isFinite(opacity)) opacity = 100;
        opacity = Math.max(0, Math.min(100, opacity));
        var notes = pc.notes || [];
        for (j = 0; j < notes.length; j++)
            warnings.push(pid + ": " + notes[j]);
        layers.push({
            id: lid, name: String(pc.name || pid),
            kind: chainPiece ? "source" : "pass",
            media: media, "pass": null,
            start_frame: winStart,
            in_frame: winStart - frameStart,
            duration_frames: winEnd - winStart,
            enabled: chainPiece, guide: !chainPiece,
            blend: blend, opacity: opacity,
            effects: [], relight_settings: null,
            keyframes: [], transition_in: null});
    }
    if (!layers.length)
        throw new Error("no usable pieces (every piece path " +
                        "escaped the export folder)");
    return {
        kind: "amvfx-timeline", schema: 1,
        name: String(manifest.timeline ||
            exportDir.replace(/[\\/]+$/, "")
                .split(/[\\/]/).pop() || "export pieces"),
        job_dir: exportDir,
        fps: Number(manifest.fps) || 24,
        frames: frameEnd + 1,
        width: Math.floor(Number(manifest.width) ||
                          Number(pieces[0].width) || 0),
        height: Math.floor(Number(manifest.height) ||
                           Number(pieces[0].height) || 0),
        scene_cuts: [], markers: [], layers: layers,
        lights: [],
        ambient: {color: "#8899bb", intensity: 0},
        relight_settings: null, warnings: warnings,
        missing: []};
}

    function buildUI(thisObj) {
        var pal = (thisObj instanceof Panel)
            ? thisObj
            : new Window("palette", "AMVFX", undefined, {resizeable: true});
        pal.orientation = "column";
        pal.alignChildren = ["fill", "top"];
        pal.spacing = 8;
        pal.margins = 10;

        pal.add("statictext", undefined, "AMVFX - Quick Panel");
        pal.add("statictext", undefined,
            "Job, generate, import, relight preset. Full studios: " +
            "Window > Extensions > AMVFX (CEP) or the desktop app.");
        var btnDoorway = pal.add("button", undefined,
            "Open full app / CEP panel (how)");
        btnDoorway.onClick = function () {
            alert("Full AMVFX studios live in the CEP panel " +
                  "(Window > Extensions > AMVFX: Generate / " +
                  "Relight / Stage / Color Correction / Timeline / " +
                  "Export / Library / Customize) and in the AMVFX " +
                  "desktop " +
                  "app. This ScriptUI panel stays a quick panel: " +
                  "job, generate, import, relight preset.");
        };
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
        var btnSplit = pal.add("button", undefined,
            "Split Scenes (one comp per shot)");
        var btnRejoin = pal.add("button", undefined,
            "Rejoin Scenes (master comp)");
        var btnZStack = pal.add("button", undefined,
            "Z-Stack (depth-sliced 3D layers + camera)");
        var btnZStackV2 = pal.add("button", undefined,
            "Z-Stack v2 + depth mesh export (WIP - experimental, " +
            "may not work yet)");

        /* Timeline library (Library-lite, v0.254.0): saved
         * timelines from <user dir>/timelines (AMVFX_USER_DIR
         * respected, else ~/.amvfx/timelines), imported with
         * the same mirrored builder core as the CEP panel. */
        var tlPanel = pal.add("panel", undefined,
            "Timeline Library");
        tlPanel.orientation = "column";
        tlPanel.alignChildren = ["fill", "top"];
        var tlList = tlPanel.add("dropdownlist", undefined, []);
        var tlRow = tlPanel.add("group");
        var btnTlRefresh = tlRow.add("button", undefined,
            "Refresh library");
        var btnTlImport = tlRow.add("button", undefined,
            "Import selected timeline to AE");
        var tlEntries = [];
        function tlLibraryDir() {
            var userDir = $.getenv("AMVFX_USER_DIR");
            if (!userDir)
                userDir = Folder("~").fsName + "/.amvfx";
            return new Folder(userDir + "/timelines");
        }
        function tlRefreshLibrary() {
            tlEntries = [];
            while (tlList.items.length)
                tlList.remove(tlList.items[0]);
            var dir = tlLibraryDir();
            var files = dir.exists
                ? (dir.getFiles("*.json") || []) : [];
            var corrupt = [];
            for (var i = 0; i < files.length; i++) {
                if (!(files[i] instanceof File)) continue;
                try {
                    files[i].encoding = "UTF-8";
                    if (!files[i].open("r")) throw new Error(
                        "unreadable");
                    var text = files[i].read();
                    files[i].close();
                    var data = (typeof JSON !== "undefined" &&
                                JSON.parse)
                        ? JSON.parse(text)
                        : eval("(" + text + ")");
                    var tl = (data && data.timeline &&
                              data.kind !== "amvfx-timeline")
                        ? data.timeline : data;
                    if (!tl || tl.kind !== "amvfx-timeline")
                        throw new Error("not a timeline");
                    var meta = (data && data.metadata) || {};
                    var label = String(meta.name || tl.name ||
                        files[i].name) + " (" +
                        (tl.frames || "?") + "f, " +
                        ((tl.layers || []).length) +
                        " layer(s))";
                    tlEntries.push({label: label, timeline: tl,
                                    file: files[i].fsName});
                    tlList.add("item", label);
                } catch (e) {
                    corrupt.push(files[i].name + ": " +
                                 e.toString());
                }
            }
            if (tlEntries.length) tlList.selection = 0;
            status.text = tlEntries.length
                ? "Timeline library: " + tlEntries.length +
                  " saved timeline(s) in " + dir.fsName +
                  (corrupt.length
                      ? " (corrupt, skipped: " +
                        corrupt.join("; ") + ")" : "")
                : "Timeline library is empty (" + dir.fsName +
                  ") - save a timeline from the desktop " +
                  "studio or the CEP panel first." +
                  (corrupt.length
                      ? " Corrupt: " + corrupt.join("; ") : "");
        }
        btnTlRefresh.onClick = function () {
            tlRefreshLibrary(); };
        btnTlImport.onClick = function () {
            var index = tlList.selection
                ? tlList.selection.index : -1;
            if (index < 0 || !tlEntries[index]) {
                alert("Pick a saved timeline first (Refresh " +
                      "library lists " +
                      tlLibraryDir().fsName + ").");
                return;
            }
            try {
                var built = amvfxBuildTimeline(
                    tlEntries[index].timeline, {
                        buildRig: amvfxBuildRelightRig,
                        addControls: null});
                status.text = "Built timeline comp " +
                    built.compName + ": " + built.created +
                    " layer(s) created" +
                    (built.skipped.length
                        ? ", skipped " +
                          built.skipped.join(", ") : "") +
                    (built.notes.length
                        ? ". Notes: " +
                          built.notes.join("; ") : ".");
            } catch (e) {
                alert("AMVFX build timeline comp failed: " +
                      e.toString());
                status.text = "Build timeline comp failed - " +
                    "see alert.";
            }
        };
        tlRefreshLibrary();

        /* Export pieces (Phase 5): import a desktop Export
         * layers folder as a comp. Conversion mirrors
         * amvfx/host_layout.pieces_to_timeline (chain enabled
         * bottom->top, guides below, window timing with
         * in_frame offset into piece media). */
        var expPanel = pal.add("panel", undefined, "Export");
        expPanel.orientation = "column";
        expPanel.alignChildren = ["fill", "top"];
        var btnPieces = expPanel.add("button", undefined,
            "Import export pieces folder into comp");
        btnPieces.onClick = function () {
            var dir = Folder.selectDialog(
                "Pick an AMVFX export pieces folder");
            if (!dir) return;
            try {
                var mf = new File(dir.fsName + "/manifest.json");
                if (!mf.exists) throw new Error(
                    "no manifest.json in " + dir.fsName +
                    " - pick the folder Export layers wrote");
                mf.encoding = "UTF-8";
                if (!mf.open("r")) throw new Error(
                    "manifest.json unreadable");
                var text = mf.read(); mf.close();
                var manifest = (typeof JSON !== "undefined" &&
                                JSON.parse)
                    ? JSON.parse(text)
                    : eval("(" + text + ")");
                var tl = amvfxPiecesToTimeline(manifest,
                                               dir.fsName);
                var built = amvfxBuildTimeline(tl, {
                    buildRig: amvfxBuildRelightRig,
                    addControls: null});
                status.text = "Built export pieces comp " +
                    built.compName + ": " + built.created +
                    " layer(s) created" +
                    (built.skipped.length
                        ? ", skipped " +
                          built.skipped.join(", ") : "") +
                    (tl.warnings.length
                        ? ". Warnings: " +
                          tl.warnings.join("; ") : ".");
            } catch (e) {
                alert("AMVFX import export pieces failed: " +
                      e.toString());
                status.text = "Import export pieces failed - " +
                    "see alert.";
            }
        };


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
            // Empty Source (the default) used to throw an
            // uncaught ExtendScript error from src.parent.fsName
            // on Import/Relight clicks instead of telling the
            // user to pick a source first.
            if (!srcPath.text) {
                alert("Pick a source file first (or Use " +
                      "Selected Clip), then generate passes.");
                return null;
            }
            var src = new File(expandHome(srcPath.text));
            if (!src.parent) {
                alert("Source file has no parent folder: " +
                      srcPath.text);
                return null;
            }
            var name = src.name;  // URI-encoded in ExtendScript
            try { name = decodeURI(name); } catch (e) {}
            var base = name.replace(/\.[^\.]+$/, "");
            return new Folder(src.parent.fsName + "/" +
                              amvfxSafeJobName(base));
        }

        btnGen.onClick = function () {
            if (!srcPath.text) { alert("Pick a source file first."); return; }
            if (!(new File(expandHome(srcPath.text))).exists) {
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
            if (!out) return;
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
            if (isWin) cmd = "cmd /v:off /c " + cd + " && " + run;
            else cmd = 'cd ' + q(amvfxDir.text) + ' && ' + run;
            status.text = "Generating... (AE is paused)";
            pal.update();
            system.callSystem(cmd);
            var manifest = new File(out.fsName + "/manifest.json");
            var fresh = manifest.exists &&
                manifest.modified.getTime() > priorStamp;
            /* An identical re-run is an engine resume/cache hit
             * and does not rewrite the manifest: accept the
             * unchanged one only when it is a valid manifest for
             * exactly this job (input/passes/profile/trim). */
            var resumed = !fresh && manifest.exists &&
                amvfxManifestMatchesJob(
                    amvfxReadManifest(out.fsName), expandHome(srcPath.text),
                    chosen, profile.selection.text,
                    selRange.start, selRange.end);
            if (fresh || resumed)
                status.text = "Done: " + out.fsName + (resumed
                    ? " (resumed existing job - manifest unchanged)"
                    : "");
            else {
                status.text = "Generation failed - no new manifest.json.";
                alert("AMVFX generation failed: no new manifest.json in " +
                      out.fsName + ". Check the AMVFX install folder (" +
                      amvfxDir.text + ") and Python (" + pyCmd.text +
                      "), or use Window > Extensions > AMVFX, which " +
                      "shows the engine's actual error output.");
            }
        };


        btnZStack.onClick = function () {
            var out = outFolder();
            if (!out || !out.exists) {
                alert("Generate passes first."); return;
            }
            var run = q(pyCmd.text) + ' -m amvfx zstack ' +
                      q(out.fsName) + ' --layers 6';
            var cmd = isWin
                ? "cmd /v:off /c cd /d " + q(amvfxDir.text) +
                  " && " + run
                : 'cd ' + q(amvfxDir.text) + ' && ' + run;
            status.text = "Exporting Z-Stack depth bands...";
            pal.update();
            system.callSystem(cmd);
            var meta = new File(out.fsName + "/zstack/zstack.json");
            if (!meta.exists) {
                status.text = "Z-Stack export failed - no " +
                    "zstack.json (depth pass present?)";
                alert("AMVFX Z-Stack failed: no zstack/zstack.json" +
                      " in " + out.fsName + ". The job needs a" +
                      " depth pass; check AMVFX folder / Python.");
                return;
            }
            /* ScriptUI has no comp builder core (that lives in
             * the CEP host); naming the doorway beats calling an
             * undefined function after a successful export. */
            status.text = "Z-Stack bands exported to " +
                out.fsName + "/zstack - build the comp from " +
                "Window > Extensions > AMVFX > Z-Stack.";
        };
        btnZStackV2.onClick = function () {
            var out = outFolder();
            if (!out || !out.exists) {
                alert("Generate passes first."); return;
            }
            var run = q(pyCmd.text) + ' -m amvfx depth-mesh ' +
                      q(out.fsName) + ' && ' + q(pyCmd.text) +
                      ' -m amvfx zstack ' + q(out.fsName) +
                      ' --layers 6';
            var cmd = isWin
                ? "cmd /v:off /c cd /d " + q(amvfxDir.text) +
                  " && " + run
                : 'cd ' + q(amvfxDir.text) + ' && ' + run;
            status.text = "Exporting depth mesh + Z-Stack v2 " +
                "bands (WIP - experimental, may not work yet)...";
            pal.update();
            system.callSystem(cmd);
            var meta = new File(out.fsName +
                "/depth_mesh_export/depth_mesh.json");
            status.text = meta.exists
                ? "Depth mesh exported to " + out.fsName +
                  "/depth_mesh_export (OBJ/PLY + Blender Cycles " +
                  "build script). Build the AE comp from Window > " +
                  "Extensions > AMVFX > Z-Stack v2 - AE is layered " +
                  "3D parallax, not a true mesh."
                : "Depth mesh export failed - no depth_mesh.json " +
                  "(alpha + depth passes present?)";
            if (!meta.exists) alert(status.text);
        };
        btnImp.onClick = function () { buildPassComp(); };
        // Returns the comp it built (or null). Build Relight Comp
        // used to re-read app.project.activeItem after importing,
        // but addComp does not make the new comp active -- so the
        // relight rename/guide/controls landed on whatever comp
        // the user happened to have open, corrupting it, while the
        // real pass comp sat untouched.
        function buildPassComp() {
            /* Undo group must close on throw too: an import/addComp
             * error used to leak the group, so the user's next
             * edits merged into "AMVFX: import passes" undo. */
            app.beginUndoGroup("AMVFX: import passes");
            try {
                var built = buildPassCompInner();
                app.endUndoGroup();
                return built;
            } catch (e) {
                try { app.endUndoGroup(); } catch (e2) {}
                alert("AMVFX import passes failed: " + e.toString());
                status.text = "Import passes failed - see alert.";
                return null;
            }
        }
        function buildPassCompInner() {
            var out = outFolder();
            if (!out || !out.exists) {
                alert("No AMVFX output folder yet.");
                return null;
            }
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
                            if (got[gi] instanceof File &&
                                    amvfxIsFrameFile(got[gi].name))
                                found.push(got[gi]);
                    }
                    found.sort(function (a, b) {
                        return amvfxNaturalCompare(a.name, b.name);
                    });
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
                        if (" mp4 mov webm mkv avi ".indexOf(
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
                    var vexts = ["mp4", "mov", "webm", "mkv", "avi"];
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
                if (item) {
                    layers.push({item: item, name: wanted[i]});
                    if (!first) first = item;
                }
                else if (declared.length && mode !== "exr")
                    missing.push(wanted[i]);
            }
            // multi-layer EXR sequence, if present
            var wantExr = !manifest || mode === "exr" ||
                exports_.exr_companion || exports_.multilayer_exr;
            var exrDir = new Folder(out.fsName + "/exr");
            if (wantExr && exrDir.exists) {
                var exrGot = exrDir.getFiles("*.exr") || [];
                var exrs = [];
                for (var xi = 0; xi < exrGot.length; xi++)
                    if (exrGot[xi] instanceof File &&
                            amvfxIsFrameFile(exrGot[xi].name))
                        exrs.push(exrGot[xi]);
                exrs.sort(function (a, b) {
                    return amvfxNaturalCompare(a.name, b.name); });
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
                    layers.push({item: exrItem, name: "exr"});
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
            /* Host audit #4: every pass used to stack ENABLED
             * with AO/EXR on top, so the comp opened on an
             * opaque data pass. Source on top/enabled, other
             * passes below as disabled guides; with no source,
             * basecolor/EXR/first pass is the enabled hero. */
            var hero = null;
            var heroNames = ["source", "basecolor", "exr"];
            for (var hi = 0; hi < heroNames.length && !hero; hi++)
                for (var hj = 0; hj < layers.length; hj++)
                    if (layers[hj].name === heroNames[hi])
                        hero = layers[hj];
            if (!hero) hero = layers[0];
            var stack = [hero];
            for (var si = 0; si < layers.length; si++)
                if (layers[si] !== hero) stack.push(layers[si]);
            for (i = stack.length - 1; i >= 0; i--) {
                var passLayer = comp.layers.add(stack[i].item);
                var isHero = stack[i] === hero;
                if (passLayer) {
                    passLayer.enabled = isHero;
                    try {
                        passLayer.guideLayer = !isHero;
                    } catch (e) {}
                }
            }
            status.text = "Comp built: " + comp.name + " (" +
                          layers.length + " pass layers @ " +
                          compFps + " fps, " + hero.name +
                          " on top, other passes disabled guides)" +
                          amvfxFpsNote(manifest, compFps) +
                          (missing.length
                              ? " — missing declared pass(es): " +
                                missing.join(", ") +
                                " (re-export the job)"
                              : "");
            comp.openInViewer();
            return comp;
        }

        btnSplit.onClick = function () {
            var out = outFolder();
            if (!out) return;
            /* Guard before importing: no cuts creates nothing. */
            var plan = amvfxScenePlan(
                amvfxReadManifest(out.fsName));
            if (plan.error) {
                alert(plan.error);
                status.text = "Split Scenes: no scene cuts.";
                return;
            }
            app.beginUndoGroup("AMVFX: split scenes");
            try {
                var baseComp = buildPassCompInner();
                if (!baseComp) {
                    app.endUndoGroup();
                    return;
                }
                var base = amvfxCompName(
                    new File(srcPath.text).name);
                var scenes = amvfxBuildSceneComps(
                    baseComp, base, plan.ranges);
                if (scenes.length) scenes[0].openInViewer();
                app.endUndoGroup();
                var names = [];
                for (var i = 0; i < scenes.length; i++)
                    names.push(scenes[i].name + " (frames " +
                        plan.ranges[i][0] + "-" +
                        (plan.ranges[i][1] - 1) + ")");
                status.text = "Split into " + scenes.length +
                    " scene comps: " + names.join(", ");
            } catch (e) {
                try { app.endUndoGroup(); } catch (e2) {}
                alert("AMVFX split scenes failed: " +
                      e.toString());
                status.text = "Split scenes failed - see alert.";
            }
        };
        btnRejoin.onClick = function () {
            var out = outFolder();
            if (!out) return;
            var base = amvfxCompName(
                new File(srcPath.text).name);
            var plan = amvfxScenePlan(
                amvfxReadManifest(out.fsName));
            var found = amvfxFindSceneComps(
                base, plan.error ? 0 : plan.ranges.length);
            if (!found.scenes.length) {
                alert("No scene comps found for " + base +
                      " (looked for " + base + "_Scene01...) " +
                      "-- run Split Scenes first. Nothing " +
                      "was created.");
                status.text = "Rejoin Scenes: no scene comps.";
                return;
            }
            if (found.missing.length) {
                alert("Missing scene comp(s) " +
                      found.missing.join(", ") + " -- re-run " +
                      "Split Scenes, or rename the scene comps " +
                      "back. Nothing was created.");
                status.text = "Rejoin Scenes: missing scene " +
                    "comp(s).";
                return;
            }
            app.beginUndoGroup("AMVFX: rejoin scenes");
            try {
                var master = amvfxBuildMasterComp(
                    base, found.scenes);
                app.endUndoGroup();
                status.text = "Rejoined " + found.scenes.length +
                    " scene comps into " + master.name;
            } catch (e) {
                try { app.endUndoGroup(); } catch (e2) {}
                alert("AMVFX rejoin scenes failed: " +
                      e.toString());
                status.text = "Rejoin scenes failed - see alert.";
            }
        };

        // ---------- Anime Relight (ALL passes, not depth alone) ----------
        var relPanel = pal.add("panel", undefined,
            "Relight - preset quick controls (all passes)");
        relPanel.orientation = "column";
        relPanel.alignChildren = ["fill", "top"];
        var REL_PRESETS = {
            "Studio Anime": {keyAz:315,keyEl:45,keyInt:1.6,keyCol:"#ffd9a8",fillInt:0.55,fillCol:"#a8c8ff",rimInt:1.1,rimCol:"#ffffff",amb:0.22,exp:1.0,cel:3,spec:1.0,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:0,backCol:"#ff88cc"},
            "Sunset": {keyAz:290,keyEl:18,keyInt:2.0,keyCol:"#ff9a3c",fillInt:0.4,fillCol:"#5a6cff",rimInt:1.6,rimCol:"#ffd23c",amb:0.18,exp:1.0,cel:3,spec:1.0,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:0,backCol:"#ff88cc"},
            "Neon Night": {keyAz:300,keyEl:25,keyInt:1.7,keyCol:"#00e5ff",fillInt:0.9,fillCol:"#ff2ea6",rimInt:1.8,rimCol:"#ff2ea6",amb:0.12,exp:1.0,cel:0,spec:1.4,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:1.0,backCol:"#7a00ff"},
            "Moonlight": {keyAz:330,keyEl:60,keyInt:1.3,keyCol:"#bcd4ff",fillInt:0.25,fillCol:"#334466",rimInt:1.4,rimCol:"#eaf2ff",amb:0.16,exp:1.0,cel:2,spec:1.0,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:0,backCol:"#ff88cc"},
            "Horror Red": {keyAz:205,keyEl:-25,keyInt:1.9,keyCol:"#ff2211",fillInt:0.45,fillCol:"#aa1100",rimInt:1.2,rimCol:"#ff5533",amb:0.16,exp:1.0,cel:2,spec:1.0,ao:0.85,shadow:0.7,line:0.8,fillAz:340,fillEl:-35,backInt:0,backCol:"#ff88cc"},
            "Anime Window": {keyAz:300,keyEl:38,keyInt:2.1,keyCol:"#ffe3b3",fillInt:0.35,fillCol:"#7a9cc6",rimInt:1.2,rimCol:"#fff3d6",amb:0.2,exp:1.0,cel:3,spec:1.0,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:0,backCol:"#ff88cc",gobo:"blinds",goboStrength:0.75,goboAngle:-18,rays:0.55,tintStrength:0.45},
            "Golden Hour": {keyAz:260,keyEl:22,keyInt:1.9,keyCol:"#ffc46b",fillInt:0.45,fillCol:"#ffe8d0",rimInt:1.3,rimCol:"#fff0b0",amb:0.25,exp:1.0,cel:0,spec:1.0,ao:0.85,shadow:0.45,line:0.8,fillAz:45,fillEl:20,backInt:0,backCol:"#ff88cc"}
        };
        var relPreset = relPanel.add("dropdownlist", undefined,
            ["Studio Anime","Sunset","Neon Night","Moonlight","Horror Red","Anime Window","Golden Hour"]);
        relPreset.selection = 0;
        function relSlider(label, min, max, val) {
            var g = relPanel.add("group");
            g.add("statictext", undefined, label);
            var s = g.add("slider", undefined, val, min, max);
            s.preferredSize.width = 150;
            var t = g.add("edittext", undefined, String(val));
            t.characters = 6;
            /* Keep the edittext reachable: setting slider.value
             * programmatically (preset pick) does not fire
             * onChanging, so preset sliders showed new positions
             * next to stale numbers. */
            s.amvfxEditText = t;
            s.amvfxSync = function () {
                t.text = String(Math.round(s.value * 100) / 100);
            };
            s.onChanging = s.amvfxSync;
            s.onChange = s.amvfxSync;
            t.onChange = function () {
                var v = parseFloat(t.text);
                if (!isNaN(v)) { s.value = v; s.amvfxSync(); }
            };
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
        var rGobo = relPanel.add("dropdownlist", undefined,
            ["none","blinds","foliage","caustics","custom"]);
        rGobo.selection = 0;
        var rGoboStrength = relSlider("Gobo strength", 0, 1, 0);
        var rGoboAngle = relSlider("Gobo angle", -90, 90, 0);
        var rGoboScale = relSlider("Gobo scale", 0.25, 4, 1);
        var rGoboSoft = relSlider("Gobo softness", 0, 1, 0.35);
        var rGoboImage = relColor("Gobo custom image path", "");
        var rRays = relSlider("God rays", 0, 2, 0);
        var rRaysFalloff = relSlider("God rays falloff", 0.1, 4, 1);
        var rTint = relColor("Shadow tint (hex)", "#3355aa");
        var rTintStrength = relSlider("Shadow tint strength", 0, 1, 0);
        var rStyle = relPanel.add("dropdownlist", undefined,
            ["anime", "realistic"]);
        rStyle.selection = 0;
        var relExtra = REL_PRESETS["Studio Anime"];
        relPreset.onChange = function () {
            var p = REL_PRESETS[relPreset.selection.text];
            if (!p) return;
            relExtra = p;
            function setSlider(slider, val) {
                slider.value = val;
                if (slider.amvfxSync) slider.amvfxSync();
            }
            setSlider(rKeyAz, p.keyAz); setSlider(rKeyEl, p.keyEl);
            setSlider(rKeyInt, p.keyInt); rKeyCol.text = p.keyCol;
            setSlider(rFillInt, p.fillInt); rFillCol.text = p.fillCol;
            setSlider(rRimInt, p.rimInt); rRimCol.text = p.rimCol;
            setSlider(rAmb, p.amb); setSlider(rExp, p.exp);
            setSlider(rCel, p.cel);
            setSlider(rSpec, p.spec); setSlider(rAo, p.ao);
            setSlider(rShadow, p.shadow); setSlider(rLine, p.line);
            rGobo.selection = ["none","blinds","foliage","caustics",
                "custom"].indexOf(p.gobo || "none");
            setSlider(rGoboStrength, p.goboStrength || 0);
            setSlider(rGoboAngle, p.goboAngle || 0);
            setSlider(rRays, p.rays || 0);
            setSlider(rTintStrength, p.tintStrength || 0);
            status.text = "Relight preset: " + relPreset.selection.text;
        };
        var relAmbientColor = "#8899bb";
        function relightSettingsJSON() {
            function light(name, az, el, inten, col, wrap, dist, rad,
                           kind) {
                return '{"name":"' + name + '","enabled":' + (inten > 0) +
                    ',"azimuth":' + az + ',"elevation":' + el +
                    ',"distance":' + dist + ',"radius":' + rad +
                    ',"color":"' + col +
                    '","intensity":' + inten + ',"wrap":' + wrap +
                    ',"kind":"' + (kind || "point") + '"}';
            }
            // Fill position + back light + per-light distance/radius
            // match the engine presets (audit 2026-12-19: back was
            // always 0, Horror fill hardcoded 45/20, distances flat).
            return '{"lights":[' +
                light("key", rKeyAz.value, rKeyEl.value, rKeyInt.value, rKeyCol.text, 0.35, 2.2, 2.5) + ',' +
                light("fill", relExtra.fillAz, relExtra.fillEl, rFillInt.value, rFillCol.text, 0.6, 2.4, 3.0) + ',' +
                light("rim", 180, 35, rRimInt.value, rRimCol.text, 0.15, 2.0, 2.2, "rim") + ',' +
                light("back", 180, 10, relExtra.backInt, relExtra.backCol, 0.5, 2.6, 3.0) +
                '],"ambient_color":"' + relAmbientColor +
                '","ambient_intensity":' + rAmb.value +
                ',"exposure":' + rExp.value +
                ',"cel_steps":' + Math.round(rCel.value) +
                ',"specular_strength":' + rSpec.value +
                ',"ao_strength":' + rAo.value +
                ',"shadow_strength":' + rShadow.value +
                ',"lineart_preserve":' + rLine.value +
                ',"contrast":' + rContrast.value +
                ',"glow_strength":' + rGlow.value +
                ',"gobo_pattern":"' + rGobo.selection.text + '"' +
                ',"gobo_strength":' + rGoboStrength.value +
                ',"gobo_angle":' + rGoboAngle.value +
                ',"gobo_scale":' + rGoboScale.value +
                ',"gobo_softness":' + rGoboSoft.value +
                ',"gobo_image":"' + String(rGoboImage.text || "")
                    .replace(/\\/g, "\\\\").replace(/"/g, "") + '"' +
                ',"god_rays_strength":' + rRays.value +
                ',"god_rays_falloff":' + rRaysFalloff.value +
                ',"shadow_tint":"' + rTint.text + '"' +
                ',"shadow_tint_strength":' + rTintStrength.value +
                ',"style":"' + rStyle.selection.text + '"}';
        }
        function writeRelightSettings(out) {
            var f = new File(out.fsName + "/relight_panel_settings.json");
            f.encoding = "UTF-8";
            f.open("w"); f.write(relightSettingsJSON()); f.close();
            return f;
        }
        /* Host audit #7: these sliders drive NOTHING (no
         * expression reads them; frames are already rendered).
         * Labelled record-only in the null name and every
         * control, and ALL lights are recorded (incl. back,
         * with x/y point from azimuth/elevation) -- re-render
         * in the panel to change the look. */
        function addRelightControls(comp) {
            var ctrl = comp.layers.addNull();
            ctrl.name = "AMVFX Relight Controls (record only - " +
                        "re-render to change)";
            ctrl.label = 9;
            function sliderCtl(name, val) {
                var fx = ctrl.property("ADBE Effect Parade").addProperty("ADBE Slider Control");
                fx.name = name + " (record only)";
                var v = parseFloat(val);
                fx.property(1).setValue(isFinite(v) ? v : 0);
            }
            function colorCtl(name, hex) {
                var fx = ctrl.property("ADBE Effect Parade").addProperty("ADBE Color Control");
                fx.name = name + " (record only)";
                var h = String(hex || "#ffffff").replace("#", "");
                if (!/^[0-9a-fA-F]{6}$/.test(h)) h = "ffffff";
                fx.property(1).setValue([
                    parseInt(h.substring(0, 2), 16) / 255,
                    parseInt(h.substring(2, 4), 16) / 255,
                    parseInt(h.substring(4, 6), 16) / 255, 1]);
            }
            function pointCtl(name, azimuth, elevation) {
                var fx = ctrl.property("ADBE Effect Parade").addProperty("ADBE Point Control");
                fx.name = name + " (record only)";
                fx.property(1).setValue(
                    amvfxLightXY(comp, azimuth, elevation));
            }
            function lightCtl(label, az, el, inten, col, enabled) {
                sliderCtl(label + " Enabled", enabled ? 1 : 0);
                sliderCtl(label + " Azimuth", az);
                sliderCtl(label + " Elevation", el);
                sliderCtl(label + " Intensity", inten);
                colorCtl(label + " Colour", col);
                pointCtl(label + " Position x/y", az, el);
            }
            lightCtl("Key", rKeyAz.value, rKeyEl.value,
                     rKeyInt.value, rKeyCol.text, rKeyInt.value > 0);
            lightCtl("Fill", relExtra.fillAz, relExtra.fillEl,
                     rFillInt.value, rFillCol.text,
                     rFillInt.value > 0);
            lightCtl("Rim", 180, 35, rRimInt.value, rRimCol.text,
                     rRimInt.value > 0);
            lightCtl("Back", 180, 10, relExtra.backInt,
                     relExtra.backCol, relExtra.backInt > 0);
            sliderCtl("Ambient", rAmb.value);
            sliderCtl("Exposure", rExp.value);
            sliderCtl("Contrast", rContrast.value);
            sliderCtl("Cel Steps", Math.round(rCel.value));
            sliderCtl("Specular", rSpec.value);
            sliderCtl("AO Strength", rAo.value);
            sliderCtl("Cast Shadows", rShadow.value);
            sliderCtl("Line-art Preserve", rLine.value);
            sliderCtl("Rays / Glow", rGlow.value);
            return ctrl;
        }
        var btnRelPreviews = relPanel.add("button", undefined,
            "Preview presets on my clip (grid comp)");
        btnRelPreviews.onClick = function () {
            var out = outFolder();
            if (!out || !out.exists) { alert("Generate passes first."); return; }
            var run = q(pyCmd.text) + ' -m amvfx relight ' +
                      q(out.fsName) + ' --preset-previews';
            var cmd = isWin
                ? "cmd /v:off /c cd /d " + q(amvfxDir.text) +
                  " && " + run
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
                         "moonlight","horror_red","anime_window",
                         "golden_hour"];
            app.beginUndoGroup("AMVFX: preset previews");
            try {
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
                    "AMVFX_Preset_Previews", w * 4, h * 2, 1, 1, 30);
                for (var j = 0; j < items.length; j++) {
                    var layer = comp.layers.add(items[j]);
                    layer.property("Position").setValue([
                        w * (j % 4) + w / 2,
                        h * Math.floor(j / 4) + h / 2]);
                }
                status.text = "Preset previews built from your clip: " +
                    comp.name + " (pick one, set it in the dropdown)";
            } else {
                status.text = "Preset previews failed - check output.";
            }
            } catch (e) {
                alert("AMVFX preset previews failed: " + e.toString());
                status.text = "Preset previews failed - see alert.";
            }
            app.endUndoGroup();
        };
        var btnRelBuild = relPanel.add("button", undefined,
            "3) Build Relight Comp (passes + record-only controls)");
        var btnRelRender = relPanel.add("button", undefined,
            "4) Render Relight + Import (all passes)");
        btnRelBuild.onClick = function () {
            var out = outFolder();
            if (!out || !out.exists) { alert("Generate passes first."); return; }
            writeRelightSettings(out);
            var comp = buildPassComp();
            if (comp instanceof CompItem) {
                app.beginUndoGroup("AMVFX: relight controls");
                try {
                    comp.name = comp.name + "_Relight";
                    var hasSource = false;
                    for (var si2 = 1; si2 <= comp.numLayers; si2++)
                        if (comp.layer(si2).name === "AMVFX_source")
                            hasSource = true;
                    if (hasSource) {
                        for (var i = 1; i <= comp.numLayers; i++) {
                            var nm = comp.layer(i).name;
                            if (nm.indexOf("AMVFX_") === 0) {
                                var isSource =
                                    nm === "AMVFX_source";
                                comp.layer(i).enabled = isSource;
                                try {
                                    comp.layer(i).guideLayer =
                                        !isSource;
                                } catch (e) {}
                            }
                        }
                    }
                    addRelightControls(comp);
                } catch (e) {
                    try { app.endUndoGroup(); } catch (e2) {}
                    alert("AMVFX relight comp failed: " +
                          e.toString());
                    status.text = "Relight comp failed - see alert.";
                    return;
                }
                app.endUndoGroup();
                status.text = "Relight comp built: " + comp.name +
                    " (source on top, passes disabled guides, " +
                    "controls null is record only - re-render " +
                    "to change the look)";
            } else {
                status.text = "Relight comp not built - no pass " +
                    "comp could be created (see alert).";
            }
        };
        btnRelRender.onClick = function () {
            var out = outFolder();
            if (!out || !out.exists) { alert("Generate passes first."); return; }
            var settingsFile = writeRelightSettings(out);
            var run = q(pyCmd.text) + ' -m amvfx relight ' + q(out.fsName) +
                      ' --settings ' + q(settingsFile.fsName);
            var cmd = isWin
                ? "cmd /v:off /c cd /d " + q(amvfxDir.text) +
                  " && " + run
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
                if (" mp4 mov webm mkv avi ".indexOf(
                        " " + container + " ") !== -1) {
                    var cand = new File(out.fsName + "/relit." +
                                        container);
                    if (cand.exists) relitMovie = cand;
                }
            } else {
                var relitExts = ["/relit.mp4", "/relit.mov",
                                 "/relit.mkv", "/relit.webm",
                                 "/relit.avi"];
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
                if (files[fi] instanceof File &&
                        amvfxIsFrameFile(files[fi].name))
                    onlyFiles.push(files[fi]);
            files = onlyFiles;
            files.sort(function (a, b) {
                return amvfxNaturalCompare(a.name, b.name); });
            if (!files.length && !relitMovie) {
                status.text = "Relight failed - no " +
                    (declaredName || "relit output") +
                    " was written.";
                return;
            }
            var waNote = "";
            app.beginUndoGroup("AMVFX: import relit");
            try {
                var io = new ImportOptions(
                    files.length ? files[0] : relitMovie);
                if (files.length > 1) io.sequence = true;
                var item = app.project.importFile(io);
                item.name = "AMVFX_relit";
                /* Work-area alignment (v0.284.0): AE imports a
                 * sequence at the Sequence Footage preference
                 * fps (default 30) unless conformed, and a
                 * work-area render (frame_range.start > 0,
                 * original frame numbers kept) must start that
                 * many frames after the source layer's in-point
                 * or it plays against the wrong source frames.
                 * conformFrameRate errors on stills, so only a
                 * real sequence (>1 file) is conformed. Invalid
                 * or missing frame_range/fps keeps the old
                 * behaviour; nothing here may crash the import. */
                var relitFps = amvfxSaneFps(record && record.fps) ||
                    amvfxManifestFps(amvfxReadManifest(out.fsName));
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
                if (files.length > 1 && relitFps > 0) {
                    try {
                        if (item.mainSource)
                            item.mainSource.conformFrameRate = relitFps;
                    } catch (eConf) {}
                }
                var comp = app.project.activeItem;
                if (comp instanceof CompItem) {
                    /* Align relit frame 0 to the source layer's
                     * in-point when known (was comp time 0, so a
                     * trimmed source played against wrong frames). */
                    var sourceLayer = null;
                    for (var li3 = 1; li3 <= comp.numLayers; li3++)
                        if (comp.layer(li3).name === "AMVFX_source")
                            sourceLayer = comp.layer(li3);
                    var layer = comp.layers.add(item);
                    layer.name = "AMVFX Relit (all passes)";
                    layer.moveToBeginning();
                    var baseIn = (sourceLayer &&
                            isFinite(sourceLayer.inPoint) &&
                            sourceLayer.inPoint > 0)
                        ? sourceLayer.inPoint : 0;
                    if (waStart > 0 && relitFps > 0) {
                        layer.startTime = baseIn + waStart / relitFps;
                        waNote = " (work-area offset +" + waStart +
                            " frame(s) at " + relitFps + " fps)";
                    } else if (baseIn > 0) {
                        layer.startTime = baseIn;
                    }
                    addRelightControls(comp);
                }
            } catch (e) {
                try { app.endUndoGroup(); } catch (e2) {}
                alert("AMVFX import relit failed: " + e.toString());
                status.text = "Import relit failed - see alert.";
                return;
            }
            app.endUndoGroup();
            status.text = "Relit imported (" +
                (files.length ? files.length + " frame(s)"
                              : relitMovie.name) +
                ", settings in relight_settings.json; " +
                "controls null is record only)" + waNote;
        };

        var btnReadLights = relPanel.add("button", undefined,
            "Read comp lights (active comp)");
        var btnBuildRig = relPanel.add("button", undefined,
            "Build rig in active comp (AE lights + controls)");
        function parseRelightSettings() {
            var text = relightSettingsJSON();
            return (typeof JSON !== "undefined" && JSON.parse)
                ? JSON.parse(text) : eval("(" + text + ")");
        }
        btnReadLights.onClick = function () {
            var comp = app.project.activeItem;
            if (!(comp instanceof CompItem)) {
                alert("Open a composition with light layers " +
                      "first -- Read comp lights scans the " +
                      "active comp. Relight settings were " +
                      "not changed.");
                return;
            }
            var result = amvfxAeLightsToSettings(
                amvfxScanCompLights(comp), comp.width,
                comp.height, parseRelightSettings());
            if (result.error) {
                alert(result.error);
                status.text = "Read comp lights: no usable lights.";
                return;
            }
            var settings = result.settings;
            var notes = result.notes.slice();
            var slots = {key: null, fill: null, rim: null,
                         back: null};
            var order = ["key", "fill", "rim", "back"];
            var extras = [], i, light;
            for (i = 0; i < settings.lights.length; i++) {
                light = settings.lights[i];
                if (slots.hasOwnProperty(light.name) &&
                        !slots[light.name])
                    slots[light.name] = light;
                else extras.push(light);
            }
            for (i = 0; i < order.length && extras.length; i++)
                if (!slots[order[i]])
                    slots[order[i]] = extras.shift();
            for (i = 0; i < extras.length; i++)
                notes.push(extras[i].name + " not applied: " +
                           "this panel holds key/fill/rim/back " +
                           "only (the CEP panel keeps up to 12)");
            function setSlider(slider, val, label) {
                if (val > 3 && label)
                    notes.push(label + " " + val +
                               " clamped to the slider max 3");
                slider.value = val;
                if (slider.amvfxSync) slider.amvfxSync();
            }
            if (slots.key) {
                setSlider(rKeyAz, slots.key.azimuth);
                setSlider(rKeyEl, slots.key.elevation);
                setSlider(rKeyInt, slots.key.intensity,
                          "key intensity");
                rKeyCol.text = slots.key.color;
                if (slots.key.kind === "spot")
                    notes.push("key spot cone not held by this " +
                               "panel; it renders as a point " +
                               "light here");
            }
            if (slots.fill) {
                relExtra.fillAz = slots.fill.azimuth;
                relExtra.fillEl = slots.fill.elevation;
                setSlider(rFillInt, slots.fill.intensity,
                          "fill intensity");
                rFillCol.text = slots.fill.color;
            }
            if (slots.rim) {
                setSlider(rRimInt, slots.rim.intensity,
                          "rim intensity");
                rRimCol.text = slots.rim.color;
                if (Math.abs(slots.rim.azimuth - 180) > 1 ||
                        Math.abs(slots.rim.elevation - 35) > 1)
                    notes.push("rim direction " +
                               Math.round(slots.rim.azimuth) +
                               "/" +
                               Math.round(slots.rim.elevation) +
                               " not held by this panel (rim is " +
                               "fixed at 180/35 here)");
            }
            if (slots.back) {
                relExtra.backInt = slots.back.intensity;
                relExtra.backCol = slots.back.color;
                if (Math.abs(slots.back.azimuth - 180) > 1 ||
                        Math.abs(slots.back.elevation - 10) > 1)
                    notes.push("back direction " +
                               Math.round(slots.back.azimuth) +
                               "/" +
                               Math.round(slots.back.elevation) +
                               " not held by this panel (back " +
                               "is fixed at 180/10 here)");
            }
            if (typeof settings.ambient_intensity === "number")
                setSlider(rAmb, settings.ambient_intensity);
            if (settings.ambient_color)
                relAmbientColor = settings.ambient_color;
            status.text = "Read " + result.count +
                " light(s) from comp " + comp.name +
                " into the relight controls." +
                (notes.length
                    ? " Notes: " + notes.join("; ") + "." : "");
        };
        btnBuildRig.onClick = function () {
            var comp = app.project.activeItem;
            if (!(comp instanceof CompItem)) {
                alert("Open a composition first -- Build rig " +
                      "adds the AE light layers to the active " +
                      "comp. Nothing was created.");
                return;
            }
            app.beginUndoGroup("AMVFX: build relight rig");
            try {
                var built = amvfxBuildRelightRig(
                    comp, parseRelightSettings(),
                    function (c) { addRelightControls(c); });
                app.endUndoGroup();
                status.text = "Built relight rig in " +
                    comp.name + ": " + built.names.join(", ") +
                    " + controls null (record only)" +
                    (built.replaced
                        ? " (replaced " + built.replaced +
                          " previous AMVFX rig layer(s))" : "") +
                    ". Read comp lights syncs AE edits back; " +
                    "re-rendering changes the AMVFX look.";
            } catch (e) {
                try { app.endUndoGroup(); } catch (e2) {}
                alert("AMVFX build rig failed: " + e.toString());
                status.text = "Build rig failed - see alert.";
            }
        };

        /* Engine plumbing LAST and collapsed (Phase 4 quick
         * panel): work first, install folder/Python only when
         * needed. Handlers above close over amvfxDir/pyCmd, which
         * are assigned here before any click can happen. */
        var plumbingToggle = pal.add("checkbox", undefined,
            "Engine setup (install folder / Python)");
        plumbingToggle.value = false;
        var plumbing = pal.add("panel", undefined, "Engine setup");
        plumbing.orientation = "column";
        plumbing.alignChildren = ["fill", "top"];
        plumbing.visible = false;
        plumbingToggle.onClick = function () {
            plumbing.visible = plumbingToggle.value;
            pal.layout.layout(true);
        };
        var g1 = plumbing.add("group");
        g1.orientation = "column";
        g1.alignChildren = ["fill", "top"];
        g1.add("statictext", undefined, "AMVFX install folder:");
        // Installer default on Windows is %LOCALAPPDATA%\AMVFX
        // (was C:\AMVFX, where nothing is installed by default, so
        // Generate failed until the folder was corrected by hand).
        var defaultDir = Folder("~").fsName + "/AMVFX";
        if (isWin) {
            var localAppData = $.getenv("LOCALAPPDATA");
            defaultDir = localAppData ? localAppData + "\\AMVFX"
                                      : "C:\\AMVFX";
        }
        var amvfxDir = g1.add("edittext", undefined, defaultDir);
        amvfxDir.characters = 42;
        var gPy = plumbing.add("group");
        gPy.add("statictext", undefined, "Python:");
        // The install's own venv python (deps live there); a bare
        // "py"/"python3" usually lacks them and failed generically.
        var pyCmd = gPy.add("edittext", undefined,
            defaultDir + (isWin ? "\\.venv\\Scripts\\python.exe"
                                : "/.venv/bin/python"));
        pyCmd.characters = 12;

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
    // Composition -> rendered to a unique temp movie via the render
    // queue with the user's other queued items unqueued first and
    // restored after (render() renders every queued item; H.264
    // template when available, else Lossless). Anything else -> a
    // plain-language error.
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
        var warnings = amvfxSelectedWarnings(sel, layer);
        if (src instanceof FootageItem) {
            if (src.file)
                return {path: src.file.fsName,
                        label: layer.name + " (" + src.name + ")",
                        startFrame: range.start, endFrame: range.end,
                        note: amvfxJoinNotes(
                            [range.note].concat(warnings))};
            return {error: "The selected layer's footage has no file " +
                           "on disk (generated or missing footage). " +
                           "Pick a file instead."};
        }
        if (src instanceof CompItem) {
            var safe = src.name.replace(/[^\w\- ]+/g, "_");
            var rendered = amvfxRenderCompCore(
                src, safe, "the selected composition");
            if (rendered.error)
                return {error: rendered.error};
            warnings.push(rendered.note);
            return {path: rendered.path,
                    label: layer.name + " (rendered comp: " +
                           src.name + ")",
                    startFrame: range.start, endFrame: range.end,
                    note: amvfxJoinNotes(
                        [range.note].concat(warnings))};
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
