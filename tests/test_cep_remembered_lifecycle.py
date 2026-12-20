"""CEP remembered settings + lifecycle (v0.227.0, host audit #5/#6).

Regressions: the CEP panel persisted only install/job/customize --
profile/speed/passes/auto-import/python/source and the whole
relight rig reset on restart; runEngine early returns never called
the callback (callers hung); the live-preview child had no 'error'
listener (spawn failure froze silently); import had no busy guard
(double-click duplicated comps); scanPasses counted stale formats
from earlier exports and the pass tags omitted relit/exr; the
saved plugin report re-rendered stale with no timestamp.

The panel JS is exercised under Node with DOM/host stubs (no AE):
sanitizer, runEngine callback contract, import guard, preview
spawn error, manifest-aware scan against real temp job folders,
and plugin-report staleness labelling.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "AE", "cep-extension", "client", "main.js")
JS = open(MAIN, encoding="utf-8").read()


def _extract(start, end):
    return JS[JS.index(start):JS.index(end)]


def _node(script, *args):
    r = subprocess.run(["node", "-e", script, *args],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr + r.stdout
    return json.loads(r.stdout.strip().splitlines()[-1])


pytestmark = pytest.mark.skipif(not shutil.which("node"),
                                reason="node not available")


def test_main_js_parses():
    r = subprocess.run(["node", "--check", MAIN],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_remembered_settings_sanitize_save_restore():
    block = _extract("var chosen = {};",
                     "/* ---------- status / progress / log")
    script = """
var PASSES = ["source","alpha","depth","normal","basecolor",
              "roughness","metallic","specular","ao"];
var PRESETS = ["studio_anime","sunset","neon_night","moonlight",
               "horror_red","golden_hour"];
function defaultLights() { return [{name:"key", enabled:true,
  azimuth:315, elevation:45, intensity:1.6, color:"#ffd9a8",
  kind:"point", x:0, y:0}]; }
var LOOK = [["exposure","Exposure",0.2,2.5,0.01,1],
            ["cel_steps","Cel steps",0,6,1,3]];
var look = {exposure: 1, cel_steps: 3};
var state = {lights: defaultLights()};
var els = {};
["profile","speedProfile","autoImport","py","src","relPreset",
 "relStyle"].forEach(function (id) {
  els[id] = {value: "", checked: false}; });
var $ = function (id) { return els[id]; };
var store = {};
var localStorage = {
  getItem: function (k) { return k in store ? store[k] : null; },
  setItem: function (k, v) { store[k] = String(v); } };
var exists = function () { return false; };
var expandHome = function (p) { return p; };
var previewSource = function () {};
store["amvfxRememberedSettings"] = JSON.stringify({version: 1,
  settings: {
    profile: "lite", speedProfile: "ultra",
    passes: ["source", "depth", "bogus", "depth"],
    autoImport: false, python: "/venv/bin/python\\nrm -rf",
    source: "/clips/a.mp4", relPreset: "sunset",
    relStyle: "realistic",
    lights: [
      {name: "key<script>", enabled: false, azimuth: 720,
       elevation: 999, intensity: 99, color: "red", kind: "laser",
       x: 5, y: -5},
      {name: "keyscript", azimuth: -90, elevation: 10,
       intensity: 1, color: "#AABBCC", kind: "rim"}],
    look: {exposure: 99, cel_steps: 2.6}}});
""" + block + """
var out = {restored: remembered,
           chosen: JSON.parse(JSON.stringify(chosen)),
           lights: state.lights, look: look};
applyRemembered(remembered);
out.dom = {profile: els.profile.value,
           speed: els.speedProfile.value,
           autoImport: els.autoImport.checked,
           py: els.py.value, src: els.src.value,
           preset: els.relPreset.value, style: els.relStyle.value};
// Edit controls, save, and confirm the stored schema round-trips.
els.profile.value = "gpu"; els.speedProfile.value = "quality";
els.autoImport.checked = true; els.relPreset.value = "";
chosen.alpha = true;
saveRemembered();
out.saved = JSON.parse(store["amvfxRememberedSettings"]);
// Junk storage falls back to defaults, never throws.
store["amvfxRememberedSettings"] = "{not json";
out.junk = loadRemembered();
store["amvfxRememberedSettings"] = JSON.stringify(
  {profile: "banana", passes: "all", lights: [], look: "x"});
out.junk2 = loadRemembered();
console.log(JSON.stringify(out));
"""
    out = _node(script)
    r = out["restored"]
    assert r["profile"] == "lite" and r["speedProfile"] == "ultra"
    assert r["passes"] == ["source", "depth"]  # bogus/dupe dropped
    assert r["autoImport"] is False
    assert "\n" not in r["python"]
    assert r["relPreset"] == "sunset" and r["relStyle"] == "realistic"
    assert out["chosen"]["source"] and out["chosen"]["depth"]
    assert not out["chosen"]["alpha"]
    key, dupe = out["lights"]
    assert key["name"] == "keyscript" and dupe["name"] == "keyscript-2"
    assert key["azimuth"] == 0 and key["elevation"] == 90
    assert key["intensity"] == 3 and key["color"] == "#ffffff"
    assert key["kind"] == "point" and key["enabled"] is False
    assert key["x"] == 1 and key["y"] == -1
    assert dupe["azimuth"] == 270 and dupe["color"] == "#aabbcc"
    assert out["look"] == {"exposure": 2.5, "cel_steps": 3}
    assert out["dom"] == {
        "profile": "lite", "speed": "ultra", "autoImport": False,
        "py": "/venv/bin/pythonrm -rf", "src": "/clips/a.mp4",
        "preset": "sunset", "style": "realistic"}
    saved = out["saved"]
    assert saved["version"] == 1
    assert saved["settings"]["profile"] == "gpu"
    assert saved["settings"]["speedProfile"] == "quality"
    assert saved["settings"]["passes"] == ["source", "alpha", "depth"]
    assert out["junk"]["profile"] == "gpu"
    assert len(out["junk"]["passes"]) == 9
    assert out["junk2"]["profile"] == "gpu"
    assert out["junk2"]["lights"][0]["name"] == "key"


def test_remembered_settings_wired_to_controls():
    for needle in (
            '$("py").addEventListener("input", saveRemembered)',
            '$("speedProfile").addEventListener("change", saveRemembered)',
            '$("autoImport").addEventListener("change", saveRemembered)',
            "cohereProfile(); saveRemembered(); });",  # chip + profile
            "applyRemembered(remembered);",
            # relight edits funnel through markCustom/preset choice
            "saveRemembered();\n}\nfunction updateFrameLabel",
            "function applyPresetChoice() {\n  saveRemembered();"):
        assert needle in JS, needle


def test_run_engine_always_calls_back():
    block = _extract("function runEngine(args, label, cb, opts) {",
                     "/* ---------- tabs ---------- */")
    script = """
var state = {busy: false};
var statuses = [];
var status = function (m, k) { statuses.push(m); };
var progress = function () {};
var logLine = function () {};
var expandHome = function (p) { return p; };
var engineCheck = function () {};
var pythonCmd = function () { return "python3"; };
var els = {amvfxDir: {value: "/install"}, log: {textContent: "x"}};
var $ = function (id) { return els[id]; };
var engineExists = true;
var exists = function () { return engineExists; };
var spawnMode = "ok";
var node = {cp: {spawn: function () {
  if (spawnMode === "throw") throw new Error("ENOENT python");
  var handlers = {};
  var child = {stdout: {on: function () {}},
               stderr: {on: function () {}},
               on: function (ev, fn) { handlers[ev] = fn; }};
  setTimeout(function () {
    if (spawnMode === "error") {
      handlers.error(new Error("spawn ENOENT"));
      handlers.close(-2);  // Node fires both: settle once
    } else handlers.close(spawnMode === "fail" ? 3 : 0);
  }, 1);
  return child;
}}};
""" + block + """
var out = {calls: []};
function record(tag) {
  return function (err) {
    out.calls.push([tag, err ? String(err.message || err) : null,
                    state.busy]); };
}
state.busy = true;
runEngine([], "Busy job", record("busy"));
state.busy = false;
var savedNode = node; node = null;
runEngine([], "No node", record("nonode"));
node = savedNode; engineExists = false;
runEngine([], "No engine", record("noengine"));
engineExists = true; spawnMode = "throw";
runEngine([], "Throw", record("throw"));
spawnMode = "error";
runEngine([], "Spawn error", record("spawnerr"));
setTimeout(function () {
  spawnMode = "fail";
  runEngine([], "Exit 3", record("fail"));
  setTimeout(function () {
    spawnMode = "ok";
    runEngine([], "OK job", record("ok"));
    setTimeout(function () {
      out.statuses = statuses;
      console.log(JSON.stringify(out));
    }, 20);
  }, 20);
}, 20);
"""
    out = _node(script)
    calls = {c[0]: c for c in out["calls"]}
    assert len(out["calls"]) == 7  # exactly once each, incl. error+close
    for tag in ("busy", "nonode", "noengine", "throw", "spawnerr",
                "fail"):
        assert calls[tag][1], tag
    # The busy rejection must not release the OTHER job's flag;
    # every path that took the flag releases it.
    assert calls["busy"][2] is True
    for tag in ("nonode", "noengine", "throw", "spawnerr", "fail"):
        assert calls[tag][2] is False, tag
    assert calls["ok"][1] is None
    assert any("already running" in s for s in out["statuses"])
    assert any("Python field" in s for s in out["statuses"])


def test_import_busy_guard():
    block = _extract("function setImportBusy(busy) {",
                     '$("imp").addEventListener')
    script = """
var state = {importBusy: false};
var els = {imp: {}, impRelight: {}, relBuild: {}};
var $ = function (id) { return els[id]; };
var statuses = [];
var status = function (m) { statuses.push(m); };
var scanPasses = function () { return ["source"]; };
var relightSettings = function () { return {}; };
var hostCalls = [], hostCb = null;
var host = function (fn, arg, cb) { hostCalls.push(fn); hostCb = cb; };
var hostResult = function (res) {
  return res.indexOf("OK:") === 0 ? res.slice(3) : null; };
var ensureMode = "pick";
var ensureJobDir = function (cb, onFail) {
  if (ensureMode === "cancel") onFail(); else cb("/job"); };
""" + block + """
var out = {};
importJob("/job", false);
out.afterFirst = {busy: state.importBusy,
                  disabled: !!els.imp.disabled,
                  hostCalls: hostCalls.length};
importJob("/job", false);  // double-click: rejected, no 2nd host call
out.afterDouble = {hostCalls: hostCalls.length,
                   rejected: statuses.some(function (s) {
                     return s.indexOf("already running") >= 0; })};
hostCb("OK:Comp1");
out.afterDone = {busy: state.importBusy,
                 disabled: !!els.imp.disabled};
// Picker-cancel exit also clears the guard.
ensureMode = "cancel";
importJob("", false);
out.afterCancel = {busy: state.importBusy};
ensureMode = "pick";
importJob("", true);
out.afterPick = {hostCalls: hostCalls.length, busy: state.importBusy};
hostCb("ERROR:boom");
out.afterHostError = {busy: state.importBusy,
                      disabled: !!els.relBuild.disabled};
console.log(JSON.stringify(out));
"""
    out = _node(script)
    assert out["afterFirst"] == {"busy": True, "disabled": True,
                                 "hostCalls": 1}
    assert out["afterDouble"] == {"hostCalls": 1, "rejected": True}
    assert out["afterDone"] == {"busy": False, "disabled": False}
    assert out["afterCancel"] == {"busy": False}
    assert out["afterPick"] == {"hostCalls": 2, "busy": True}
    assert out["afterHostError"] == {"busy": False, "disabled": False}


def test_preview_spawn_error_names_fix():
    block = _extract("var previewTimer = null, previewSeq = 0",
                     '$("frameScrub").addEventListener')
    script = """
var state = {jobDir: "/job", frame: 0, frameCount: 3};
var statuses = [];
var status = function (m) { statuses.push(m); };
var renderHandles = function () {};
var expandHome = function (p) { return p; };
var pythonCmd = function () { return "/bad/python"; };
var activePreset = function () { return ""; };
var relightSettings = function () { return {}; };
var seqFiles = function () { return ["frame_0000.png"]; };
var fileUrl = function (p) { return "file://" + p; };
var els = {amvfxDir: {value: "/install"}, stageImg: {},
           stageEmpty: {classList: {add: function () {},
                                    remove: function () {}}}};
var $ = function (id) { return els[id]; };
var node = {cp: {spawn: function () {
  var handlers = {};
  var child = {stdout: {on: function () {}},
               stderr: {on: function () {}},
               kill: function () {},
               on: function (ev, fn) { handlers[ev] = fn; }};
  setTimeout(function () {
    handlers.error(new Error("spawn /bad/python ENOENT"));
    handlers.close(-2);
  }, 1);
  return child;
}}};
""" + block + """
renderPreview();
setTimeout(function () {
  console.log(JSON.stringify({statuses: statuses,
    img: els.stageImg.src || "",
    childCleared: previewChild === null}));
}, 30);
"""
    out = _node(script)
    assert len(out["statuses"]) == 1  # error+close settled once
    assert "/bad/python" in out["statuses"][0]
    assert "Python field" in out["statuses"][0]
    assert out["img"].endswith("/job/source/frame_0000.png")
    assert out["childCleared"] is True


def _job(tmp, manifest=None, files=(), relight=None):
    job = tmp / "clip_amvfx"
    job.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (job / "manifest.json").write_text(json.dumps(manifest))
    if relight is not None:
        (job / "relight_settings.json").write_text(json.dumps(relight))
    for rel in files:
        f = job / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    return str(job)


def _scan(*job_dirs):
    block = _extract("var SEQ_RE =", "function setJobDir(p) {")
    script = """
var fs = require("fs");
var node = {fs: fs};
var PASSES = ["source","alpha","depth","normal","basecolor",
              "roughness","metallic","specular","ao"];
var exists = function (p) { try { return fs.existsSync(p); }
                            catch (e) { return false; } };
""" + block + """
var out = process.argv.slice(1).map(function (d) {
  return scanPasses(d); });
console.log(JSON.stringify(out));
"""
    return _node(script, *job_dirs)


def test_scan_passes_manifest_aware(tmp_path):
    # Sequence job (png): stale jpg frames + stale movie don't count;
    # declared-but-absent depth doesn't count; relit/exr companion do.
    seq = _job(tmp_path / "a",
               manifest={"passes": ["source", "alpha", "depth"],
                         "exports": {"output_mode": "sequence",
                                     "image_format": "png",
                                     "exr_companion": True}},
               files=["source/frame_0000.png",
                      "alpha/frame_0000.jpg", "alpha.mp4",
                      "depth/frame_0000.png",
                      "relit/frame_0000.png", "exr/frame_0000.exr",
                      "normal/frame_0000.png"],
               relight={"output_mode": "sequence",
                        "image_format": "png"})
    # Video job: only declared container; stale sequence ignored;
    # relit declared video but only stale relit sequence present.
    vid = _job(tmp_path / "b",
               manifest={"passes": ["source", "alpha"],
                         "exports": {"output_mode": "video",
                                     "video_files": ["source.mov",
                                                     "alpha.mov"]}},
               files=["source.mov", "alpha.mp4",
                      "alpha/frame_0000.png",
                      "relit/frame_0000.png", "exr/frame_0000.exr"],
               relight={"output_mode": "video",
                        "video_container": "mov"})
    # EXR job: per-pass folders/movies are stale, only exr (+relit).
    exr = _job(tmp_path / "c",
               manifest={"passes": ["source", "depth"],
                         "exports": {"output_mode": "exr"}},
               files=["exr/frame_0000.exr", "source/frame_0000.png",
                      "depth.mp4", "relit.mov"],
               relight={"output_mode": "video",
                        "video_container": "mov"})
    # Legacy job (no manifest): whatever is on disk counts.
    legacy = _job(tmp_path / "d",
                  files=["source/frame_0000.jpg", "alpha.webm",
                         "relit/frame_0000.png",
                         "exr/frame_0000.exr"])
    got = _scan(seq, vid, exr, legacy)
    assert got[0] == ["source", "depth", "relit", "exr"]
    assert got[1] == ["source"]
    assert got[2] == ["relit", "exr"]
    assert got[3] == ["source", "alpha", "relit", "exr"]


def test_pass_tags_include_relit_and_exr():
    assert 'PASSES.concat(["relit", "exr"])' in JS


def test_plugin_report_timestamp_and_stale_label():
    block = _extract("function renderPluginReport(",
                     '$("detectPlugins").addEventListener')
    script = """
function makeEl() {
  return {children: [], textContent: "", className: "",
          appendChild: function (c) { this.children.push(c); },
          addEventListener: function () {}};
}
var box = makeEl();
Object.defineProperty(box, "innerHTML", {
  set: function (v) { if (v === "") this.children = []; }});
var $ = function () { return box; };
var document = {createElement: makeEl};
var host = function () {};
var hostResult = function () { return null; };
var report = {plugins: {glow: {detected: true, name: "Deep Glow",
                               vendor: "Plugin Everything"}},
              presets: {}};
""" + block + """
renderPluginReport(report, "2026-12-19T12:00:00.000Z", true);
var stale = box.children.map(function (c) { return c.textContent; });
renderPluginReport(report, "2026-12-19T12:00:00.000Z", false);
var fresh = box.children.map(function (c) { return c.textContent; });
renderPluginReport(report, "", true);
var unknown = box.children.map(function (c) { return c.textContent; });
console.log(JSON.stringify({stale: stale, fresh: fresh,
                            unknown: unknown}));
"""
    out = _node(script)
    assert "Saved plugin detection from" in out["stale"][0]
    assert "may be stale" in out["stale"][0]
    assert "2026" in out["stale"][0]
    assert out["fresh"][0].startswith("Detected ")
    assert "stale" not in out["fresh"][0]
    assert "may be stale" in out["unknown"][0]
    # Storage wraps the report with its detection time; a bare
    # pre-timestamp report restores as stale with unknown age.
    assert "detected_at: detectedAt" in JS
    assert "savedReport.detected_at, true" in JS
    assert "renderPluginReport(savedReport, \"\", true)" in JS


def test_version_sync():
    # Derived from VERSION, not hardcoded: the hardcoded form went
    # stale for four bundles (0.229.0 asserted through v0.233.0).
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert version.count(".") == 2
    for rel in ("amvfx/__init__.py", "desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert version in open(os.path.join(ROOT, rel),
                               encoding="utf-8").read(), rel
    blender = open(os.path.join(
        ROOT, "Blender Export", "amvfx_blender_export",
        "__init__.py"), encoding="utf-8").read()
    tuple_version = "(" + ", ".join(version.split(".")) + ")"
    assert tuple_version in blender
