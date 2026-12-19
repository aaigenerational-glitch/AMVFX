"""Evening bundle truth (v0.216.0): AE import format truth.

Regressions (anchor audit 2026-12-18): the CEP host fell back from
the manifest-declared image format/movie container to any stale
sequence/container left by an earlier export, collected missing
declared passes but returned unqualified OK, imported a stale exr/
into sequence jobs, and relit import preferred a stale relit/
sequence over the declared movie while ignoring
relight_settings.json. The ScriptUI panel had the same fallbacks.
Declared mode is now exclusive in both (mirroring host_layout.py);
filesystem scan is legacy/no-manifest only, and missing declared
passes are named in the result.

The CEP host logic runs for real under Node with AE stubs backed
by temp job folders. Run:
python tests/test_evening_ae_import_truth.py
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = open(os.path.join(
    ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")).read()
PANEL = open(os.path.join(ROOT, "AE/AMVFX_Panel.jsx")).read()
CLIENT = open(os.path.join(
    ROOT, "AE/cep-extension/client/index.html")).read()

HARNESS = r"""
const fs = require("fs"), os = require("os"), path = require("path");
class File {
  constructor(p) { this.fsName = p; this.name = path.basename(p);
    this.exists = fs.existsSync(p) && fs.statSync(p).isFile(); }
  open() { this._t = fs.readFileSync(this.fsName, "utf8"); return true; }
  read() { return this._t; } close() {}
}
class Folder {
  constructor(p) { this.fsName = p;
    this.exists = fs.existsSync(p) && fs.statSync(p).isDirectory(); }
  getFiles(pat) {
    const ext = pat.slice(1);
    return fs.readdirSync(this.fsName)
      .filter(n => n.endsWith(ext))
      .map(n => new File(path.join(this.fsName, n)));
  }
}
class ImportOptions { constructor(f) { this.file = f; } }
class CompItem {}
const imported = [];
const app = {
  beginUndoGroup() {}, endUndoGroup() {},
  project: {
    activeItem: null,
    importFile(io) {
      imported.push(io.file.fsName + (io.sequence ? "|seq" : ""));
      return {name: "", width: 640, height: 360, pixelAspect: 1,
              duration: 1, frameRate: 24, mainSource: {}};
    },
    items: { addComp(name) {
      return {name, numLayers: 0, openInViewer() {},
              layers: {add() {}}};
    } },
  },
};
eval(fs.readFileSync(process.argv[1], "utf8"));
function job(files) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "amvfx-job-"));
  for (const [rel, body] of Object.entries(files)) {
    const p = path.join(dir, rel);
    fs.mkdirSync(path.dirname(p), {recursive: true});
    fs.writeFileSync(p, body);
  }
  return dir;
}
function check(label, cond, extra) {
  if (!cond) { console.error("FAIL " + label + " " + (extra || ""));
               process.exit(1); }
}
// 1. Sequence job: declared jpeg only; stale png + stale movie
//    ignored; missing declared alpha named in the OK payload.
let dir = job({
  "manifest.json": JSON.stringify({passes: ["source", "depth", "alpha"],
    frames: 2, fps: 24, exports: {output_mode: "sequence",
    image_format: "jpeg", fps: 24}}),
  "source/frame_0000.jpg": "x", "source/frame_0001.jpg": "x",
  "source/frame_0000.png": "stale",
  "depth/frame_0000.jpg": "x", "depth.mp4": "stale",
});
imported.length = 0;
let res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("seq ok", res.indexOf("OK:") === 0, res);
check("seq missing named", res.indexOf("missing declared") !== -1 &&
      res.indexOf("alpha") !== -1, res);
check("seq jpeg only", imported.length === 2 &&
      imported.every(p => p.endsWith(".jpg") || p.endsWith(".jpg|seq")),
      imported.join(","));
// 2. Video job: declared .mov only; stale sequence/.mp4 ignored;
//    a crafted ../ declared name never escapes the job folder.
dir = job({
  "manifest.json": JSON.stringify({passes: ["source", "depth"],
    frames: 2, exports: {output_mode: "video",
    video_files: ["source.mov", "../depth.mov"], fps: 24}}),
  "source.mov": "x", "source.mp4": "stale",
  "source/frame_0000.png": "stale", "depth/frame_0000.png": "stale",
});
imported.length = 0;
res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("video mov only", imported.length === 1 &&
      imported[0].endsWith("source.mov"), imported.join(","));
check("video missing depth", res.indexOf("depth") !== -1, res);
// 3. EXR job: stale per-pass folders ignored, exr/ imported.
dir = job({
  "manifest.json": JSON.stringify({passes: ["source", "depth"],
    frames: 2, exports: {output_mode: "exr", fps: 24}}),
  "source/frame_0000.png": "stale",
  "exr/frame_0000.exr": "x", "exr/frame_0001.exr": "x",
});
imported.length = 0;
res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("exr only", imported.length === 1 &&
      imported[0].indexOf("exr") !== -1, imported.join(","));
check("exr no missing", res.indexOf("missing") === -1, res);
// 4. Relit declared video: stale relit/ + relit.mp4 ignored.
dir = job({
  "relight_settings.json": JSON.stringify({output_mode: "video",
    video_container: "webm", fps: 24}),
  "relit/frame_0000.png": "stale", "relit.mp4": "stale",
  "relit.webm": "x",
  "manifest.json": JSON.stringify({passes: ["source"], frames: 1,
    exports: {output_mode: "sequence", image_format: "png"}}),
  "source/frame_0000.png": "x",
});
imported.length = 0;
res = amvfxImportRelitJson(JSON.stringify({jobDir: dir, settings: {}}));
check("relit webm", imported[0].endsWith("relit.webm"),
      imported.join(","));
// 5. Relit declared sequence missing: error names the declared
//    output instead of importing the stale movie.
dir = job({
  "relight_settings.json": JSON.stringify({output_mode: "sequence",
    image_format: "tiff", fps: 24}),
  "relit/frame_0000.png": "stale", "relit.mp4": "stale",
});
res = amvfxImportRelitJson(JSON.stringify({jobDir: dir, settings: {}}));
check("relit declared missing", res.indexOf("ERROR:") === 0 &&
      res.indexOf("relit/ (tif sequence)") !== -1, res);
// 6. Legacy job (no manifest): filesystem scan still imports.
dir = job({"source/frame_0000.png": "x", "depth.mp4": "x"});
imported.length = 0;
res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("legacy scan", res.indexOf("OK:") === 0 &&
      imported.length === 2, res + " " + imported.join(","));
console.log("HOST_HARNESS_OK");
"""


def test_cep_host_import_truth_under_node(tmp_path=None):
    host_js = os.path.join(ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")
    r = subprocess.run(["node", "-e", HARNESS, host_js],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "HOST_HARNESS_OK" in r.stdout


def test_scriptui_panel_parity():
    # Same exclusive declared-mode logic; ExtendScript is ES3, so
    # no Array.filter/map in either panel surface.
    for src in (HOST, PANEL):
        assert 'mode === "exr"' in src
        assert 'mode === "video"' in src
        assert 'mode === "sequence"' in src
        assert "relight_settings.json" in src
        assert "missing declared" in src
        assert ".filter(" not in src
    assert "amvfxMissingSuffix" in HOST
    assert "declaredName" in PANEL


def test_cep_client_favicon_and_theme_color():
    assert 'rel="icon"' in CLIENT
    assert "../images/IconDark.png" in CLIENT
    assert os.path.exists(os.path.join(
        ROOT, "AE/cep-extension/images/IconDark.png"))
    assert 'name="theme-color"' in CLIENT


if __name__ == "__main__":
    test_cep_host_import_truth_under_node()
    test_scriptui_panel_parity()
    test_cep_client_favicon_and_theme_color()
    print("evening AE import truth: all checks passed")
