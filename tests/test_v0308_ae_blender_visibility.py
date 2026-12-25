"""v0.308.0: AE precomp render-template fix + Blender visibility.

AE root cause: applyTemplate("H.264") named no stock template
(stock: "H.264 – Match Render Settings – 15 Mbps"), the throw
was swallowed, Lossless on Windows writes AVI, the temp name
was guessed .mov, om.file was never read back, and the
freshness gate checked the guessed path — a good .avi was
rejected as "did not produce a fresh movie file" and orphaned.
The shared render core (CEP host + ScriptUI mirror, parity
asserted) enumerates templates, re-fetches the output module,
derives the extension from Format, gates on the read-back
actual path (any of .avi/.mov/.mp4), pre-deletes/cleans
siblings, and names template/module/Format/expected-vs-actual/
queue-status/caught-errors in every failure. Error code 6662
is undocumented officially and was unattributable while errors
were swallowed; nothing here invents a meaning for it.

Blender root causes: one monolith panel whose collapsed state
persisted, builders that never switched workspace/editor
(invisible success), plate inside the default Cube, status-bar
-only feedback, no version in the panel, registration without
rollback, unguarded draw, stale manual zips (v0.288 in tree).
Mock/static only — real AE/Blender on John's machine is the
gate.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import types
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


HOST = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
PANEL = _read("AE", "AMVFX_Panel.jsx")
CLIENT = _read("AE", "cep-extension", "client", "main.js")


def _core_block(src):
    start = src.index("/* AMVFX-RENDER-CORE-BEGIN */")
    end = src.index("/* AMVFX-RENDER-CORE-END */")
    return src[start:end]


def _extract(src, name):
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


def _dedent_lines(src):
    return "\n".join(line.strip()
                      for line in src.strip().splitlines())


def test_ae_render_core_parity_both_hosts():
    assert _dedent_lines(_core_block(HOST)) == \
        _dedent_lines(_core_block(PANEL))
    for src in (HOST, PANEL):
        # The buggy call and guessed-extension gate are gone.
        assert 'om.applyTemplate("H.264")' not in src
        assert 'templateName === "H.264" ? ".mp4" : ".mov"' \
            not in src
        assert "amvfxRenderCompCore(" in src
        # Real stock names, enumeration, refetch, Format, readback.
        assert "om.templates" in src
        assert r"/^H\.264.*15\s*Mbps/i" in src
        assert r"/^H\.264.*40\s*Mbps/i" in src
        assert "Lossless with Alpha" in src
        assert "rqItem.outputModules[1]" in src
        assert "getSettings" in src
        assert "om.file.fsName" in src
        assert "Diagnostics: template tried=" in src
    # CEP preview / VID_EXTS accept .avi too.
    assert 'var VID_EXTS = ["mp4", "mov", "webm", "mkv", "avi"]' \
        in CLIENT
    assert "avi" in CLIENT.split("function renderPreview")[0] \
        .rsplit("mp4|mov", 1)[-1][:40] or \
        r"/\.(mp4|mov|webm|m4v|avi)$/i" in CLIENT
    assert '["mp4", "mov", "webm", "mkv", "avi"]' in HOST
    assert '["mp4", "mov", "webm", "mkv", "avi"]' in PANEL


AE_HARNESS = r"""
const fs = require("fs");
var RealDate = Date;
Date = function () { return new RealDate(1700000000000); };
Date.now = function () { return 1700000000000; };
Math.random = function () { return 0.123456789; };
var registry = {};
function File(p) { this.fsName = p; }
Object.defineProperty(File.prototype, "exists", {
    get: function () { return !!registry[this.fsName]; }});
Object.defineProperty(File.prototype, "length", {
    get: function () {
        return registry[this.fsName]
            ? registry[this.fsName].length : 0; }});
Object.defineProperty(File.prototype, "modified", {
    get: function () {
        return registry[this.fsName]
            ? registry[this.fsName].modified : null; }});
File.prototype.remove = function () {
    delete registry[this.fsName]; return true; };
var Folder = {temp: {fsName: "/tmp/amvfx-test"}};
var RQItemStatus = {QUEUED: 1, UNQUEUED: 2, RENDERING: 3,
                    DONE: 4, FAILED: 5, USER_STOPPED: 6};
var GetSettingsFormat = {STRING: "STRING"};
var app = null;
eval(fs.readFileSync(process.argv[2], "utf8"));

var STEM = "/tmp/amvfx-test/AMVFX_selected_MyComp_" +
           "1700000000000_123456789_0";
function writeFile(path, length, modified) {
    registry[path] = {length: length === undefined ? 999 : length,
                      modified: modified ||
                          new RealDate(1700000000000)};
}
function makeOM(state, generation) {
    var om = {name: state.omName || "Output Module 1"};
    Object.defineProperty(om, "templates", {
        get: function () {
            if (state.templatesThrow)
                throw new Error("templates exploded");
            return state.templates; }});
    om.applyTemplate = function (name) {
        state.applyCalls.push(name);
        if (state.invalidateOnApply) state.generation++;
        var spec = (state.apply || {})[name];
        if (spec && spec.throw) throw new Error(spec.throw);
        if (spec) {
            if (spec.format !== undefined)
                state.format = spec.format;
            if (spec.omName) state.omName = spec.omName;
        }
        state.applied = name;
    };
    om.getSettings = function (fmt) {
        state.getSettingsCalls.push(fmt);
        if (state.getSettingsThrow)
            throw new Error("getSettings exploded");
        return {Format: state.format};
    };
    Object.defineProperty(om, "file", {
        get: function () {
            return state.filePath
                ? {fsName: state.filePath} : null; },
        set: function (f) {
            if (generation !== state.generation)
                throw new Error("stale output module reference");
            var path = f.fsName;
            if (state.rewriteExt)
                path = path.replace(/\.[^.]+$/,
                                    state.rewriteExt);
            state.filePath = path;
            state.expectedPath = f.fsName;
        }});
    return om;
}
function runScenario(cfg) {
    registry = {};
    (cfg.preFiles || []).forEach(function (pf) {
        writeFile(STEM + pf.ext, pf.length,
                  pf.stale ? new RealDate(1600000000000)
                           : undefined); });
    var state = {templates: cfg.templates || [],
                 format: cfg.format || "",
                 apply: cfg.apply || {},
                 applyCalls: [], getSettingsCalls: [],
                 generation: 0,
                 invalidateOnApply: !!cfg.invalidateOnApply,
                 templatesThrow: !!cfg.templatesThrow,
                 getSettingsThrow: !!cfg.getSettingsThrow,
                 rewriteExt: cfg.rewriteExt || "",
                 omName: cfg.omName || "Output Module 1",
                 filePath: "", expectedPath: "", applied: ""};
    var others = [{render: true}, {render: false}];
    var rqItem = {render: false, status: RQItemStatus.QUEUED,
                  removed: false,
                  remove: function () { this.removed = true; }};
    var oms = {};
    Object.defineProperty(rqItem, "outputModules", {
        get: function () {
            var mods = {};
            Object.defineProperty(mods, "1", {
                get: function () {
                    state.refetches =
                        (state.refetches || 0) + 1;
                    if (!oms[state.generation])
                        oms[state.generation] =
                            makeOM(state, state.generation);
                    return oms[state.generation]; }});
            return mods; }});
    var queue = {rendering: !!cfg.rendering, numItems: 2,
        item: function (i) { return others[i - 1]; },
        items: {add: function (src) { return rqItem; }},
        render: function () {
            if (cfg.renderThrow)
                throw new Error(cfg.renderThrow);
            rqItem.status = cfg.status === "FAILED"
                ? RQItemStatus.FAILED : RQItemStatus.DONE;
            if (cfg.writeExt)
                writeFile(STEM + cfg.writeExt,
                          cfg.writeLength);
            if (cfg.writeActual)
                writeFile(state.filePath, cfg.writeLength);
        }};
    app = {project: {renderQueue: queue}};
    var res = amvfxRenderCompCore({name: "MyComp"}, "MyComp",
                                  "the selected composition");
    return {path: res.path || "", note: res.note || "",
            error: res.error || "",
            template: res.template || "",
            format: res.format || "",
            applyCalls: state.applyCalls,
            getSettingsCalls: state.getSettingsCalls,
            refetches: state.refetches || 0,
            expectedPath: state.expectedPath,
            files: Object.keys(registry).sort(),
            others: others.map(function (o) { return o.render; }),
            removed: rqItem.removed};
}
var EN = "H.264 \u2013 Match Render Settings \u2013 ";
var out = {};
out.stockEnDash = runScenario({
    templates: ["Lossless", EN + "40 Mbps", EN + "15 Mbps",
                "Lossless with Alpha"],
    format: "H.264", writeActual: true});
out.stockHyphen = runScenario({
    templates: ["H.264 - Match Render Settings - 15 Mbps"],
    format: "H.264", writeActual: true});
out.only40 = runScenario({
    templates: [EN + "40 Mbps", "Lossless"],
    format: "H.264", writeActual: true});
out.only5 = runScenario({
    templates: [EN + "5 Mbps", EN + "15 Mbps"],
    apply: {}, format: "H.264", writeActual: true});
out.only5Alone = runScenario({
    templates: [EN + "5 Mbps"], format: "H.264",
    writeActual: true});
out.losslessAvi = runScenario({
    templates: ["Lossless"], format: "Video for Windows",
    rewriteExt: ".avi", writeActual: true});
out.losslessAviUnknownFormat = runScenario({
    templates: ["Lossless"], format: "",
    getSettingsThrow: true, rewriteExt: ".avi",
    writeActual: true});
out.macMov = runScenario({
    templates: ["Lossless with Alpha"], format: "QuickTime",
    writeActual: true});
out.customExact = runScenario({
    templates: ["H.264"], format: "H.264", writeActual: true});
out.customNamed = runScenario({
    templates: ["H.264 \u2013 Custom \u2013 15 Mbps"],
    format: "H.264", writeActual: true});
out.applyThrowsThen40 = runScenario({
    templates: [EN + "15 Mbps", EN + "40 Mbps"],
    apply: {}, format: "H.264", writeActual: true});
out.applyThrowsThen40.apply = null;
out.applyThrows = runScenario({
    templates: [EN + "15 Mbps", EN + "40 Mbps"],
    apply: (function () { var a = {};
        a[EN + "15 Mbps"] = {throw: "template exploded"};
        return a; })(),
    format: "H.264", writeActual: true});
out.allApplyThrowDefault = runScenario({
    templates: ["Lossless"],
    apply: {"Lossless": {throw: "no lossless today"}},
    format: "QuickTime", writeActual: true});
out.invalidate = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    invalidateOnApply: true, writeActual: true});
out.staleSiblingNoWrite = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    preFiles: [{ext: ".avi", stale: true},
               {ext: ".mp4", stale: true}]});
out.staleSiblingFreshWrite = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    preFiles: [{ext: ".avi", stale: true}],
    writeActual: true});
out.zeroByte = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    writeActual: true, writeLength: 0});
out.failed = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    status: "FAILED", writeActual: true});
out.renderThrows = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    omName: "H.264 OM", renderThrow: "render exploded 6662",
    writeExt: ".avi"});
out.siblingOnlyWrite = runScenario({
    templates: ["Lossless"], format: "QuickTime",
    writeExt: ".avi"});
out.templatesThrow = runScenario({
    templates: [], templatesThrow: true, format: "H.264",
    writeActual: true});
out.getSettingsThrowsH264 = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    getSettingsThrow: true, writeActual: true});
out.alreadyRendering = runScenario({
    templates: [EN + "15 Mbps"], format: "H.264",
    rendering: true, writeActual: true});
console.log(JSON.stringify(out));
"""


def _run_ae_harness(tmp_path, core_src, name):
    node = shutil.which("node")
    if not node:
        pytest.skip("node unavailable")
    helpers = "\n".join(
        _extract(HOST, fn) for fn in
        ("amvfxDisableOtherQueueItems",
         "amvfxRestoreQueueItems"))
    core_js = tmp_path / (name + "_core.js")
    core_js.write_text(helpers + "\n" + core_src)
    harness = tmp_path / (name + "_harness.js")
    harness.write_text(AE_HARNESS)
    r = subprocess.run([node, str(harness), str(core_js)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def ae(tmp_path_factory):
    return _run_ae_harness(tmp_path_factory.mktemp("ae"),
                           _core_block(HOST), "host")


def test_ae_stock_and_custom_templates(ae):
    en = "H.264 \u2013 Match Render Settings \u2013 "
    assert ae["stockEnDash"]["template"] == en + "15 Mbps"
    assert ae["stockEnDash"]["path"].endswith(".mp4")
    assert "H.264" in ae["stockEnDash"]["note"]
    assert en + "15 Mbps" in ae["stockEnDash"]["note"]
    assert ae["stockEnDash"]["others"] == [True, False]
    assert ae["stockEnDash"]["removed"] is True
    assert ae["stockHyphen"]["template"].endswith("15 Mbps")
    assert ae["only40"]["template"] == en + "40 Mbps"
    # 15 wins over 5; 5 alone is picked (not shadowed by 15).
    assert ae["only5"]["template"] == en + "15 Mbps"
    assert ae["only5Alone"]["template"] == en + "5 Mbps"
    assert ae["customExact"]["template"] == "H.264"
    assert ae["customNamed"]["path"].endswith(".mp4")


def test_ae_lossless_avi_and_mac_mov_regression(ae):
    avi = ae["losslessAvi"]
    assert avi["path"].endswith(".avi"), avi
    assert "Video for Windows" in avi["note"]
    assert ".avi" in avi["note"]
    # The original bug shape: Format unreadable, expected .mov,
    # AE rewrote om.file to .avi — accepted, not orphaned.
    unknown = ae["losslessAviUnknownFormat"]
    assert unknown["expectedPath"].endswith(".mov")
    assert unknown["path"].endswith(".avi"), unknown
    assert "getSettings" in unknown["note"]
    assert ae["macMov"]["path"].endswith(".mov")
    assert "QuickTime" in ae["macMov"]["note"]
    # Sibling-only write: extension alone never rejects.
    assert ae["siblingOnlyWrite"]["path"].endswith(".avi")


def test_ae_apply_throws_invalidation_and_enumeration(ae):
    assert ae["applyThrows"]["template"].endswith("40 Mbps")
    assert "template exploded" in ae["applyThrows"]["note"]
    default = ae["allApplyThrowDefault"]
    assert default["template"] == "default"
    assert default["path"].endswith(".mov")
    assert "no lossless today" in default["note"]
    # OM invalidated by applyTemplate: refetched, still succeeds.
    assert ae["invalidate"]["path"].endswith(".mp4")
    assert ae["invalidate"]["refetches"] >= 3
    # Enumeration throws: stock en-dash names tried, succeeds.
    assert ae["templatesThrow"]["template"].endswith("15 Mbps")
    assert ae["getSettingsThrowsH264"]["path"].endswith(".mp4")
    assert ae["alreadyRendering"]["error"]
    assert "already rendering" in ae["alreadyRendering"]["error"]
    assert ae["alreadyRendering"]["others"] == [True, False]


def test_ae_freshness_failure_cleanup_and_diagnostics(ae):
    stale = ae["staleSiblingNoWrite"]
    assert "did not produce a fresh movie file" in stale["error"]
    assert stale["files"] == []  # stale siblings cleaned
    for token in ("template tried=", "template applied=",
                  "output module=", "Format=", "expected=",
                  "actual=", "queue status=DONE", "errors="):
        assert token in stale["error"], token
    fresh = ae["staleSiblingFreshWrite"]
    assert fresh["path"].endswith(".mp4")
    assert not any(f.endswith(".avi") for f in fresh["files"])
    zero = ae["zeroByte"]
    assert "fresh movie file" in zero["error"]
    assert zero["files"] == []
    failed = ae["failed"]
    assert "did not finish" in failed["error"]
    assert "FAILED" in failed["error"]
    assert failed["files"] == []
    thrown = ae["renderThrows"]
    assert "render exploded 6662" in thrown["error"]
    assert "H.264 OM" in thrown["error"]
    assert 'Format="H.264"' in thrown["error"]
    assert "expected=" in thrown["error"]
    assert "actual=" in thrown["error"]
    assert thrown["files"] == []  # orphan .avi cleaned
    assert thrown["others"] == [True, False]


def test_ae_scriptui_core_same_behaviour(tmp_path):
    panel_core = "\n".join(
        line[4:] if line.startswith("    ") else line
        for line in _core_block(PANEL).splitlines())
    out = _run_ae_harness(tmp_path, panel_core, "panel")
    assert out["losslessAvi"]["path"].endswith(".avi")
    assert out["stockEnDash"]["template"].endswith("15 Mbps")
    assert out["renderThrows"]["files"] == []


# ------------------------------------------------------------------
# Blender
# ------------------------------------------------------------------

@pytest.fixture(scope="module")
def addon():
    spec = importlib.util.spec_from_file_location(
        "amvfx_blender_export_v0308", os.path.join(
            ROOT, "Blender Export", "amvfx_blender_export",
            "__init__.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Layout:
    def __init__(self, record=None):
        self.record = record if record is not None else []
        self.enabled = True

    def label(self, text="", icon=None):
        self.record.append(("label", text))

    def prop(self, props, name, **kw):
        self.record.append(("prop", name))

    def operator(self, idname, text=None, icon=None):
        self.record.append(("operator", idname))
        return types.SimpleNamespace(entry_path="")

    def box(self):
        return _Layout(self.record)

    def row(self, align=False):
        return _Layout(self.record)

    def column(self, align=False):
        return _Layout(self.record)

    def texts(self):
        return [v for kind, v in self.record if kind == "label"]


class _Props:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __getattr__(self, name):
        if name in ("z_depth_enabled", "prefer_mp4"):
            return False
        return ""


def _context(props=None, **kw):
    scene = types.SimpleNamespace(
        amvfx=props if props is not None else _Props(),
        objects=[])
    return types.SimpleNamespace(scene=scene, **kw)


def test_blender_panel_structure(addon):
    parent = addon.AMVFX_PT_panel
    assert parent.bl_idname == "AMVFX_PT_workspace"
    assert parent.bl_idname != "AMVFX_PT_panel"  # resets state
    assert parent.bl_category == "AMVFX"
    assert parent.bl_options == set()
    subs = [addon.AMVFX_PT_generate, addon.AMVFX_PT_relight,
            addon.AMVFX_PT_stage, addon.AMVFX_PT_color,
            addon.AMVFX_PT_timeline, addon.AMVFX_PT_export]
    assert [c.bl_label for c in subs] == [
        "Generate", "Relight", "Stage", "Color", "Timeline",
        "Export"]
    assert [c.bl_order for c in subs] == list(range(6))
    for cls in subs:
        assert cls.bl_parent_id == "AMVFX_PT_workspace"
        assert cls.bl_category == "AMVFX"
        assert cls.bl_space_type == "VIEW_3D"
        assert cls in addon.classes
    assert addon.AMVFX_PT_generate.bl_options == set()
    assert addon.AMVFX_PT_export.bl_options == set()
    for cls in subs[1:5]:
        assert cls.bl_options == {"DEFAULT_CLOSED"}, cls
    assert addon.classes.index(parent) < \
        addon.classes.index(addon.AMVFX_PT_generate)


def test_blender_panel_version_last_result_and_draw_guard(
        addon, monkeypatch):
    props = _Props(job_dir="/jobs/shot01",
                   last_result="Built AMVFX plate: 5 passes; "
                               "Reveal: framed in the viewport.")
    ctx = _context(props)
    parent = addon.AMVFX_PT_panel()
    parent.layout = _Layout()
    parent.draw(ctx)
    texts = parent.layout.texts()
    assert any(addon.AMVFX_VERSION in t and
               "amvfx_blender_export" in t for t in texts), texts
    parent.layout = _Layout()
    parent.draw_header(ctx)
    assert any(addon.AMVFX_VERSION in t
               for t in parent.layout.texts())
    assert "shot01" in parent.layout.texts()

    gen = addon.AMVFX_PT_generate()
    gen.layout = _Layout()
    old_bpy = addon.bpy
    addon.bpy = types.SimpleNamespace(
        path=types.SimpleNamespace(abspath=lambda p: p))
    try:
        gen.draw(ctx)
    finally:
        addon.bpy = old_bpy
    record = gen.layout.record
    labels = [v for k, v in record if k == "label"]
    assert labels[0] == "Generate"
    assert "Last result" in labels
    assert any("Built AMVFX plate" in t for t in labels)
    # Last result sits above the job folder field.
    assert record.index(("label", "Last result")) < \
        record.index(("prop", "job_dir"))

    # A section that raises draws an error label, never raises.
    monkeypatch.setattr(
        addon, "_draw_relight",
        lambda layout, context: (_ for _ in ()).throw(
            RuntimeError("boom")))
    relight = addon.AMVFX_PT_relight()
    relight.layout = _Layout()
    relight.draw(ctx)
    assert any("Relight section failed to draw" in t and
               "boom" in t for t in relight.layout.texts())


class _Workspaces:
    def __init__(self, items=()):
        self._items = list(items)

    def get(self, name):
        return next((w for w in self._items
                     if w.name == name), None)

    def __iter__(self):
        return iter(self._items)


def _area(kind, width=800, height=600):
    region = types.SimpleNamespace(
        type="UI", active_panel_category="Item")
    space = types.SimpleNamespace(
        shading=types.SimpleNamespace(type="SOLID"))
    return types.SimpleNamespace(
        type=kind, width=width, height=height,
        regions=[region,
                 types.SimpleNamespace(type="WINDOW")],
        spaces=types.SimpleNamespace(active=space))


def _reveal_bpy(addon, workspaces, window):
    return types.SimpleNamespace(
        data=types.SimpleNamespace(workspaces=workspaces),
        context=types.SimpleNamespace(window=window),
        path=types.SimpleNamespace(abspath=lambda p: p))


def test_blender_reveal_workspace_present_and_category(addon):
    vse_area = _area("SEQUENCE_EDITOR")
    video_ws = types.SimpleNamespace(
        name="Video Editing",
        screens=[types.SimpleNamespace(areas=[vse_area])])
    view_area = _area("VIEW_3D")
    layout_ws = types.SimpleNamespace(
        name="Layout",
        screens=[types.SimpleNamespace(areas=[view_area])])
    window = types.SimpleNamespace(
        scene=types.SimpleNamespace(name="Scene"),
        workspace=layout_ws,
        screen=layout_ws.screens[0])
    # Switching workspace changes the screen, like real Blender.
    class _Window(types.SimpleNamespace):
        @property
        def workspace(self):
            return self.__dict__["_workspace"]

        @workspace.setter
        def workspace(self, value):
            self.__dict__["_workspace"] = value
            self.screen = value.screens[0]

    window = _Window(scene=window.scene, screen=window.screen)
    window.workspace = layout_ws
    window.screen = layout_ws.screens[0]
    new_scene = types.SimpleNamespace(name="AMVFX_VSE")
    ctx = _context(window=window)
    old = addon.bpy
    addon.bpy = _reveal_bpy(
        addon, _Workspaces([layout_ws, video_ws]), window)
    try:
        note = addon._reveal(ctx, "vse", scene=new_scene)
    finally:
        addon.bpy = old
    assert window.scene is new_scene
    assert window.workspace is video_ws
    assert "Video Editing" in note
    assert view_area.regions[0].active_panel_category == "AMVFX"


def test_blender_reveal_absent_converts_largest_viewport(addon):
    small = _area("VIEW_3D", 200, 200)
    big = _area("VIEW_3D", 1200, 800)
    screen = types.SimpleNamespace(areas=[small, big])
    window = types.SimpleNamespace(
        scene=types.SimpleNamespace(name="Scene"),
        workspace=types.SimpleNamespace(name="Layout",
                                        screens=[screen]),
        screen=screen)
    scene = types.SimpleNamespace(
        name="AMVFX_Comp", compositing_node_group="TREE")
    ctx = _context(window=window)
    old = addon.bpy
    addon.bpy = _reveal_bpy(addon, _Workspaces([]), window)
    try:
        note = addon._reveal(ctx, "compositor", scene=scene,
                             tree="TREE")
    finally:
        addon.bpy = old
    assert big.type == "NODE_EDITOR"
    assert small.type == "VIEW_3D"
    space = big.spaces.active
    assert space.tree_type == "CompositorNodeTree"
    assert space.node_tree == "TREE"
    assert space.show_backdrop is True
    assert "converted" in note and "Compositing" in note
    assert small.regions[0].active_panel_category == "AMVFX"


def test_blender_reveal_scene_switch_failure_named(addon):
    class _Window:
        workspace = types.SimpleNamespace(name="Layout",
                                          screens=[])
        screen = types.SimpleNamespace(areas=[])

        @property
        def scene(self):
            return types.SimpleNamespace(name="Scene")

        @scene.setter
        def scene(self, value):
            raise RuntimeError("scene locked")

    window = _Window()
    ctx = _context(window=window)
    old = addon.bpy
    addon.bpy = _reveal_bpy(addon, _Workspaces([]), window)
    try:
        note = addon._reveal(
            ctx, "vse",
            scene=types.SimpleNamespace(name="AMVFX_VSE"))
    finally:
        addon.bpy = old
    assert "could not switch" in note
    assert "AMVFX_VSE" in note and "scene locked" in note


def test_blender_plate_reveal_cube_select_frame_shading(addon):
    selected = []
    plate = types.SimpleNamespace(
        name="AMVFX_Plate", type="MESH", location=(0, 0, 0),
        dimensions=(3.56, 2.0, 0.0), scale=(1.78, 1, 1),
        select_set=lambda v: selected.append(("plate", v)))
    cube = types.SimpleNamespace(
        name="Cube", type="MESH", location=(0, 0, 0),
        rotation_euler=(0, 0, 0), scale=(1, 1, 1),
        dimensions=(2, 2, 2), parent=None, modifiers=[],
        data=types.SimpleNamespace(materials=[]),
        hide_viewport=False,
        hide_get=lambda: False,
        hide_set=lambda v: setattr(cube, "hidden", v))
    area = _area("VIEW_3D")
    screen = types.SimpleNamespace(areas=[area])
    window = types.SimpleNamespace(screen=screen)

    class _Objects(list):
        active = None

    view_layer = types.SimpleNamespace(
        objects=_Objects([plate, cube]))
    ctx = _context(window=window, view_layer=view_layer)
    ctx.scene.objects = [cube, plate]
    framed = []

    class _Override:
        def __enter__(self):
            return None

        def __exit__(self, *a):
            return False

    old = addon.bpy
    addon.bpy = types.SimpleNamespace(
        data=types.SimpleNamespace(objects=[cube, plate],
                                   workspaces=_Workspaces([])),
        context=types.SimpleNamespace(
            window=window,
            temp_override=lambda **kw: _Override()),
        ops=types.SimpleNamespace(view3d=types.SimpleNamespace(
            view_selected=lambda: framed.append(True))),
        path=types.SimpleNamespace(abspath=lambda p: p))
    try:
        note = addon._reveal_plate(ctx, plate)
    finally:
        addon.bpy = old
    assert cube.hide_viewport is True
    assert getattr(cube, "hidden", None) is True
    assert "hid the untouched default 'Cube'" in note
    assert "not deleted" in note
    assert view_layer.objects.active is plate
    assert ("plate", True) in selected
    assert area.spaces.active.shading.type == "MATERIAL"
    assert framed == [True]
    assert "Material Preview" in note
    assert "framed" in note

    # A modified Cube is left alone and named as such.
    cube.hide_viewport = False
    cube.location = (0.5, 0, 0)
    addon.bpy = types.SimpleNamespace(
        data=types.SimpleNamespace(objects=[cube, plate],
                                   workspaces=_Workspaces([])),
        context=types.SimpleNamespace(window=window),
        ops=types.SimpleNamespace(view3d=types.SimpleNamespace(
            view_selected=lambda: None)),
        path=types.SimpleNamespace(abspath=lambda p: p))
    try:
        note = addon._reveal_plate(ctx, plate)
    finally:
        addon.bpy = old
    assert cube.hide_viewport is False
    assert "left your 'Cube' alone" in note


def test_blender_registration_rollback_and_guarded_unregister(
        addon):
    registered, unregistered = [], []

    def register_class(cls):
        if len(registered) == 2:
            raise RuntimeError("register boom")
        registered.append(cls)

    scene_type = types.SimpleNamespace()
    fake = types.SimpleNamespace(
        utils=types.SimpleNamespace(
            register_class=register_class,
            unregister_class=lambda c: unregistered.append(c)),
        types=types.SimpleNamespace(Scene=scene_type),
        app=types.SimpleNamespace(handlers=types.SimpleNamespace(
            frame_change_post=[])),
        context=types.SimpleNamespace(
            preferences=types.SimpleNamespace(addons={})))
    old = addon.bpy
    addon.bpy = fake
    try:
        with pytest.raises(RuntimeError, match="register boom"):
            addon.register()
        # Rolled back in reverse; no Scene.amvfx, no handler.
        assert unregistered == list(reversed(registered))
        assert not hasattr(scene_type, "amvfx")
        assert fake.app.handlers.frame_change_post == []

        # Guarded unregister: one failure does not stop the rest.
        scene_type.amvfx = object()
        calls = []

        def unregister_class(cls):
            calls.append(cls)
            if len(calls) == 3:
                raise RuntimeError("unregister boom")

        fake.utils.unregister_class = unregister_class
        failures = addon.unregister()
        assert len(calls) == len(addon.classes)
        assert len(failures) == 1
        assert not hasattr(scene_type, "amvfx")
        # Double-disable is guarded too.
        failures = addon.unregister()
        assert isinstance(failures, list)
    finally:
        addon.bpy = old


def test_blender_duplicate_copies_warning(addon):
    ctx = types.SimpleNamespace(preferences=types.SimpleNamespace(
        addons={"amvfx_blender_export": object(),
                "bl_ext.user_default.amvfx_blender_export":
                object()}))
    copies = addon._duplicate_addon_copies(ctx)
    assert len(copies) == 2
    warning = addon._duplicate_warning(ctx)
    assert "both AMVFX copies are enabled" in warning
    assert "disable one" in warning
    one = types.SimpleNamespace(preferences=types.SimpleNamespace(
        addons={"bl_ext.user_default.amvfx_blender_export":
                object()}))
    assert addon._duplicate_warning(one) == ""


def test_blender_operator_poll_picker_last_result(
        addon, monkeypatch, tmp_path):
    props = _Props(job_dir="", last_result="")
    ctx = _context(props)
    assert addon.AMVFX_OT_build_everything.poll(ctx) is True
    assert addon.AMVFX_OT_build_everything.poll(None) is False
    assert addon.AMVFX_OT_import_export_pieces_vse.poll(ctx)

    # Empty folder: invoke opens the picker instead of failing.
    picked = []
    ctx.window_manager = types.SimpleNamespace(
        fileselect_add=lambda op: picked.append(op))
    op = addon.AMVFX_OT_build_everything()
    op.directory = ""
    op.report = lambda level, msg: None
    assert op.invoke(ctx, None) == {"RUNNING_MODAL"}
    assert picked == [op]

    # Picked folder is applied, result kept in last_result.
    orig_build_everything = addon.build_everything
    monkeypatch.setattr(
        addon, "build_everything",
        lambda context: (object(), "Build Everything: plate. "
                                   "Reveal: framed."))
    op.directory = str(tmp_path)
    assert op.execute(ctx) == {"FINISHED"}
    monkeypatch.setattr(addon, "build_everything",
                        orig_build_everything)
    assert props.job_dir == str(tmp_path)
    assert "Reveal: framed" in props.last_result

    # Named empty-field errors from the builders themselves.
    old = addon.bpy
    addon.bpy = types.SimpleNamespace(
        path=types.SimpleNamespace(abspath=lambda p: p))
    try:
        empty = _context(_Props(job_dir=""))
        for builder in (addon.build_plate,
                        addon.build_everything,
                        addon.build_compositor):
            result, msg = builder(empty)
            assert result is None
            assert "AMVFX Job Folder field is empty" in msg
        missing = _context(_Props(job_dir="/no/such/job"))
        result, msg = addon.build_everything(missing)
        assert result is None and "not a folder" in msg
        assert "/no/such/job" in msg
        result, msg = addon.build_export_pieces_vse(
            _context(_Props(export_pieces_dir="")))
        assert result is None
        assert "Export Pieces Folder field is empty" in msg
    finally:
        addon.bpy = old


def _load_builder(name, rel):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, rel))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_zip_builders_produce_current_version(tmp_path):
    version = _read("VERSION").strip()
    build_zip = _load_builder(
        "blender_build_zip_v0308", "Blender Export/build_zip.py")
    ext_out, _ = build_zip.build_extension(tmp_path / "ext.zip")
    legacy_out, _ = build_zip.build_legacy(
        tmp_path / "legacy.zip")
    with zipfile.ZipFile(ext_out) as z:
        manifest = z.read("blender_manifest.toml").decode()
        init = z.read("__init__.py").decode()
    assert f'version = "{version}"' in manifest
    tuple_version = "(" + ", ".join(version.split(".")) + ")"
    assert f'"version": {tuple_version}' in init
    assert 'bl_idname = "AMVFX_PT_workspace"' in init
    with zipfile.ZipFile(legacy_out) as z:
        assert "amvfx_blender_export/__init__.py" in z.namelist()
        manifest = z.read(
            "amvfx_blender_export/blender_manifest.toml").decode()
    assert f'version = "{version}"' in manifest

    build_cep = _load_builder("ae_build_cep_v0308",
                              "AE/build_cep.py")
    cep_out, _ = build_cep.build(tmp_path / "cep.zip")
    with zipfile.ZipFile(cep_out) as z:
        manifest = z.read("CSXS/manifest.xml").decode()
        host = z.read("host/AMVFX_Host.jsx").decode()
        client = z.read("client/main.js").decode()
    assert f'ExtensionBundleVersion="{version}"' in manifest
    assert "AMVFX-RENDER-CORE-BEGIN" in host
    assert '"avi"' in client


def test_installer_enables_exactly_one_blender_copy():
    installer = _load_builder("amvfx_installer_v0308",
                              "installer/install.py")
    expr = installer.blender_enable_expr()
    assert "addon_disable(module=_other)" in expr
    assert "addon_enable(module=_want)" in expr
    assert "bpy.app.version >= (4, 2, 0)" in expr
    assert "save_userpref" in expr
    compile(expr, "<blender_enable_expr>", "exec")


def test_version_coherence_v0308(addon):
    assert _read("VERSION").strip() == "0.308.0"
    from amvfx import __version__
    assert __version__ == "0.308.0"
    assert addon.AMVFX_VERSION == "0.308.0"
    assert '"version": "0.308.0"' in _read(
        "desktop", "package.json")
    assert 'version = "0.308.0"' in _read(
        "Blender Export", "amvfx_blender_export",
        "blender_manifest.toml")
    assert '"version": (0, 308, 0)' in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
    assert 'ExtensionBundleVersion="0.308.0"' in _read(
        "AE", "cep-extension", "CSXS", "manifest.xml")
    assert '__version__ = "0.308.0"' in _read(
        "DaVinci", "AMVFX_Resolve.py")
