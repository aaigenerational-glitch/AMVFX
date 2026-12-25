"""AE render-queue safety + ScriptUI quoting/resume/undo (v0.225.0).

Host audit #2/#3: both AE hosts called renderQueue.render() with
the user's whole queue still queued, rendered a selected precomp
to a fixed temp name that was never deleted (a failed render
returned the previous comp's movie), ScriptUI/legacy q() only
stripped double quotes ($(...) executed on macOS, %VAR% expanded
on Windows), Generate success was manifest-mtime-only so an
engine resume/cache hit reported failure, ScriptUI undo groups
leaked on throw, and relight preset sliders left their edittexts
stale. The CEP host helpers are executed under Node with AE
objects stubbed; the ScriptUI panel (an IIFE needing a real AE
Panel) gets static contracts + parity checks against the host
helpers, and both files pass `node --check` on a .js copy. Real
AE execution still needs John's machine.
"""
import json
import os
import re
import shutil
import subprocess
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = open(os.path.join(
    ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")).read()
PANEL = open(os.path.join(ROOT, "AE/AMVFX_Panel.jsx")).read()
BOTH = [HOST, PANEL]


def _extract(src, name):
    """Function source by brace balancing (strings/regexes in these
    helpers contain no unbalanced braces)."""
    start = src.index("function %s(" % name)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[start:j + 1]
    raise AssertionError(name)


def _dedent(src):
    return "\n".join(line.strip() for line in src.splitlines())


def test_render_queue_isolated_in_both_hosts():
    for src in BOTH:
        # Other queued items unqueued BEFORE ours is added (so
        # render() renders only the selected precomp), restored
        # after on every path, refused while already rendering.
        assert src.index("disabled = amvfxDisableOtherQueueItems();") \
            < src.index("app.project.renderQueue.items.add(src)")
        assert "amvfxRestoreQueueItems(disabled)" in src
        assert "rq.rendering" in src
        assert "queued[i].render = false" in src
        assert "disabled[i].render = true" in src
        assert "could not be re-queued" in src
        # Unique temp stem, sibling pre-delete, freshness gate on
        # the ACTUAL om.file path + DONE + non-empty (v0.308.0:
        # the guessed-.mov gate rejected Lossless .avi output):
        # a stale/partial movie is discarded, never returned.
        assert '"/AMVFX_selected_" + safe + ".mp4"' not in src
        assert "amvfxUniqueTempStem(safe)" in src
        assert "Math.random()" in src
        assert "amvfxRemoveRenderFiles(" in src
        assert "rqStatus !== RQItemStatus.DONE" in src
        assert "f.modified.getTime() >= renderStarted - 2000" in src
        assert "f.length > 0" in src
        assert "partial temp" in src
        assert 'om.applyTemplate("H.264")' not in src
        # Warnings: multi-select, layer effects, alpha flattening.
        assert "layers are selected; only the" in src
        assert "ADBE Effect Parade" in src
        assert "not included" in src
        assert "H.264 has no alpha" in src
        assert "RGB+Alpha" in src


def test_shell_quoting_contracts():
    for src in BOTH:
        # No outer cmd /c "..." wrapper (it would put ^% back
        # inside quotes) and delayed expansion forced off.
        assert 'cmd /c "' not in src
        assert "cmd /v:off /c" in src
        # POSIX single-quote + Windows quote-segment/^% quoting.
        assert "'\\\\''" in src or "'\\''" in src
        assert 'flush(); out += "^" + c;' in src
        assert 'c === "%" || c === \'"\'' in src
    # Legacy host profile/passes are validated, not interpolated.
    assert 'p[3] !== "lite" && p[3] !== "gpu"' in HOST
    assert '" --passes " + chosen.join(",")' in HOST


def test_resume_success_and_undo_and_preset_sync():
    for src in BOTH:
        assert "amvfxManifestMatchesJob(" in src
        assert "resumed existing job" in src
    # Panel Generate: fresh OR resume-match, not mtime-only.
    assert "var resumed = !fresh && manifest.exists" in PANEL
    assert "if (fresh || resumed)" in PANEL
    # ScriptUI undo groups close on throw at every site
    # (import, preset previews, relight controls, import relit,
    # split scenes, rejoin scenes, build relight rig,
    # build timeline comp v0.254).
    assert PANEL.count('app.beginUndoGroup(') == 8
    assert "buildPassCompInner" in PANEL
    for label in ("preset previews", "relight controls",
                  "import relit"):
        seg = PANEL[PANEL.index('app.beginUndoGroup("AMVFX: %s")'
                                 % label):]
        # v0.289.0: relit import grew (fps conform +
        # work-area offset) before its catch.
        seg = seg[:4600]
        assert "try {" in seg and "catch (e)" in seg, label
        assert "app.endUndoGroup();" in seg, label
    # Preset sliders sync their edittexts.
    assert "s.amvfxEditText = t;" in PANEL
    assert "s.amvfxSync = function" in PANEL
    assert PANEL.count("setSlider(r") >= 12
    assert "rKeyAz.value = p.keyAz" not in PANEL


def test_panel_host_helper_parity():
    for name in ("amvfxJoinNotes", "amvfxSelectedWarnings",
                 "amvfxDisableOtherQueueItems",
                 "amvfxRestoreQueueItems", "amvfxUniqueTempStem",
                 "amvfxRenderCompCore",
                 "amvfxManifestMatchesJob"):
        assert _dedent(_extract(HOST, name)) == \
            _dedent(_extract(PANEL, name)), name


def test_extendscript_syntax_via_node_check(tmp_path):
    node = shutil.which("node")
    if not node:
        return
    for name, src in (("host", HOST), ("panel", PANEL)):
        copy = tmp_path / (name + ".js")
        copy.write_text(src)
        r = subprocess.run([node, "--check", str(copy)],
                           capture_output=True, text=True)
        assert r.returncode == 0, (name, r.stderr)


def test_host_helpers_executed_under_node(tmp_path):
    node = shutil.which("node")
    if not node:
        return
    harness = tmp_path / "harness.js"
    harness.write_text(textwrap.dedent("""
        const fs = require("fs");
        var $ = {os: "Windows 10"};
        function Folder(p) { return {fsName: "/home/test"}; }
        Folder.temp = {fsName: "/tmp"};
        function File(p) {
            this.fsName = p; this.exists = !!File._exists;
            this.length = 123;
            this.modified = new Date(1700000000000);
        }
        File.prototype.remove = function () {
            this.exists = false; return true; };
        var app = {project: {renderQueue: null}};
        var RQItemStatus = {QUEUED: 1, UNQUEUED: 2, DONE: 3};
        eval(fs.readFileSync(process.argv[2], "utf8"));
        var out = {};
        out.winPct = q("C:\\\\100%\\\\clip $(x) & y.mp4");
        out.winTrail = q("C:\\\\AMVFX\\\\");
        out.winQuote = q('C:\\\\a"b');
        out.winBang = q("C:\\\\!PATH!\\\\clip.mp4");
        $.os = "Mac OS X";
        out.mac = q("/Users/o'brien/$(touch pwn) `id`.mp4");
        out.macTilde = q("~/AMVFX");
        // manifest job match
        function manifest(over) {
            var m = {app: "AMVFX", input: "clip.mp4", frames: 10,
                passes: ["alpha", "source"],
                request: {input: {name: "clip.mp4", size: 123,
                    mtime_ns: 1700000000000 * 1000000},
                    passes: ["alpha", "source"], profile: "lite",
                    start_frame: 0, end_frame: 0}};
            for (var k in over) m[k] = over[k];
            return m;
        }
        // File stub: exists so size/mtime are checked. The matcher
        // constructs File itself; make exists true via prototype.
        File._exists = true;
        out.match = amvfxManifestMatchesJob(manifest({}),
            "/x/clip.mp4", ["source", "alpha"], "gpu", -1, -1);
        var bad = manifest({}); bad.request.passes = ["alpha"];
        out.badPasses = amvfxManifestMatchesJob(bad,
            "/x/clip.mp4", ["source", "alpha"], "gpu", -1, -1);
        var badSize = manifest({});
        badSize.request.input.size = 999;
        out.badSize = amvfxManifestMatchesJob(badSize,
            "/x/clip.mp4", ["source", "alpha"], "gpu", -1, -1);
        var gpu = manifest({});
        gpu.passes = ["normal", "source"];
        gpu.request.passes = ["normal", "source"];
        gpu.request.profile = "gpu";
        gpu.request.start_frame = 5; gpu.request.end_frame = 9;
        out.matchGpuTrim = amvfxManifestMatchesJob(gpu,
            "/x/clip.mp4", ["source", "normal"], "gpu", 5, 9);
        out.badTrim = amvfxManifestMatchesJob(gpu,
            "/x/clip.mp4", ["source", "normal"], "gpu", -1, -1);
        out.badApp = amvfxManifestMatchesJob(
            manifest({app: "Other"}), "/x/clip.mp4",
            ["source", "alpha"], "gpu", -1, -1);
        // render queue snapshot/restore
        var items = [{render: true}, {render: false},
                     {render: true}];
        app.project.renderQueue = {rendering: false, numItems: 3,
            item: function (i) { return items[i - 1]; }};
        var disabled = amvfxDisableOtherQueueItems();
        out.disabledCount = disabled.length;
        out.afterDisable = items.map(function (i) {
            return i.render; });
        out.restoreFailures = amvfxRestoreQueueItems(disabled);
        out.afterRestore = items.map(function (i) {
            return i.render; });
        app.project.renderQueue.rendering = true;
        try { amvfxDisableOtherQueueItems(); out.renderingThrew =
            false; } catch (e) { out.renderingThrew = true; }
        out.afterRenderingRefusal = items.map(function (i) {
            return i.render; });
        // unique temp stem + warnings
        File._exists = false;
        var t1 = amvfxUniqueTempStem("My Comp");
        var t2 = amvfxUniqueTempStem("My Comp");
        out.tempUnique = t1 !== t2 &&
            t1.indexOf("/tmp/AMVFX_selected_My Comp_") === 0 &&
            !/\\.(mp4|mov|avi)$/.test(t1);
        var layer = {name: "L1", property: function () {
            return {numProperties: 2}; }};
        out.warnings = amvfxSelectedWarnings([layer, layer], layer);
        console.log(JSON.stringify(out));
    """))
    host_js = tmp_path / "host.js"
    host_js.write_text(HOST)
    r = subprocess.run([node, str(harness), str(host_js)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    # Windows: % caret-escaped outside quotes, $()/& literal in
    # quotes, trailing backslash doubled, ! literal (with /v:off).
    assert out["winPct"] == '"C:\\100"^%"\\clip $(x) & y.mp4"'
    assert out["winTrail"] == '"C:\\AMVFX\\\\"'
    assert out["winQuote"] == '"C:\\a"^""b"'
    assert out["winBang"] == '"C:\\!PATH!\\clip.mp4"'
    # macOS: single-quoted, $(...) and backticks cannot execute.
    assert out["mac"] == \
        "'/Users/o'\\''brien/$(touch pwn) `id`.mp4'"
    assert out["macTilde"] == "'/home/test/AMVFX'"
    assert out["match"] is True
    assert out["badPasses"] is False
    assert out["badSize"] is False
    assert out["matchGpuTrim"] is True
    assert out["badTrim"] is False
    assert out["badApp"] is False
    assert out["disabledCount"] == 2
    assert out["afterDisable"] == [False, False, False]
    assert out["restoreFailures"] == 0
    assert out["afterRestore"] == [True, False, True]
    assert out["renderingThrew"] is True
    assert out["afterRenderingRefusal"] == [True, False, True]
    assert out["tempUnique"] is True
    assert len(out["warnings"]) == 2
    assert "only the first" in out["warnings"][0]
    assert "2 effect(s)" in out["warnings"][1]
