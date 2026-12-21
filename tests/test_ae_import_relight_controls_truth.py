"""AE import truth + relight controls honesty (v0.230.0, host
audit #4/#7).

Regressions: sequence sort was lexicographic (frame_10000 before
frame_9999) and any *.png in a pass folder counted as a frame;
manifest fps was parseFloat-trusted with no finite/cap check; all
passes stacked enabled with opaque AO/EXR on top instead of the
source; the relit layer landed at comp time 0 instead of the
source layer's in-point; the controls null's decorative sliders
were unlabelled and the CEP host recorded only the key light
(no fill/rim/back, no x/y). Now: natural sort + frame_* filter,
finite fps capped at 240 with the fallback named, source
top/enabled with other passes disabled guides, relit aligned to
the source in-point, and a record-only-labelled null recording
every light with x/y from azimuth/elevation.

The CEP host logic runs for real under Node with AE stubs.
Run: python tests/test_ae_import_relight_controls_truth.py
"""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = open(os.path.join(
    ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")).read()
PANEL = open(os.path.join(ROOT, "AE/AMVFX_Panel.jsx")).read()
CLIENT = open(os.path.join(
    ROOT, "AE/cep-extension/client/main.js")).read()
INDEX = open(os.path.join(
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
class CompItem {
  constructor(name, w, h, pa, dur, fps) {
    this.name = name; this.width = w; this.height = h;
    this.duration = dur; this.frameRate = fps;
    this._layers = [];
    const self = this;
    this.layers = {
      add(item) {
        const layer = {name: item.name, source: item, enabled: true,
          guideLayer: false, inPoint: 0, startTime: 0,
          moveToBeginning() {
            const i = self._layers.indexOf(layer);
            self._layers.splice(i, 1); self._layers.unshift(layer);
          }};
        self._layers.unshift(layer); return layer;
      },
      addNull() {
        const ctrl = {name: "", label: 0, effects: [],
          property() { return { addProperty(matchName) {
            const fx = {matchName, name: "", value: null,
              property() { return { setValue(v) { fx.value = v; } }; }};
            ctrl.effects.push(fx); return fx;
          } }; } };
        self._layers.unshift(ctrl); self.nullLayer = ctrl;
        return ctrl;
      }
    };
  }
  get numLayers() { return this._layers.length; }
  layer(i) { return this._layers[i - 1]; }
  openInViewer() {}
}
const imported = [], comps = [];
const app = {
  beginUndoGroup() {}, endUndoGroup() {},
  project: {
    activeItem: null,
    importFile(io) {
      imported.push(io.file.fsName + (io.sequence ? "|seq" : ""));
      return {name: "", width: 1000, height: 500, pixelAspect: 1,
              duration: 2, frameRate: 24, mainSource: {}};
    },
    items: { addComp(name, w, h, pa, dur, fps) {
      const comp = new CompItem(name, w, h, pa, dur, fps);
      comps.push(comp); return comp;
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
// fps: finite only, capped at 240, named fall-through.
check("fps cap", amvfxManifestFps({fps: 1e9}) === 240);
check("fps inf falls through",
      amvfxManifestFps({exports: {fps: Infinity}, fps: 24}) === 24);
check("fps string refused", amvfxManifestFps({fps: "24"}) === 0);
check("fps bool refused", amvfxManifestFps({fps: true}) === 0);
check("fps junk refused",
      amvfxManifestFps({exports: {fps: "24junk"},
                        request: {export_fps: 12}}) === 12);
check("natural sort", amvfxNaturalCompare(
  "frame_9999.png", "frame_10000.png") < 0);
check("frame filter", amvfxIsFrameFile("frame_0001.png") &&
      !amvfxIsFrameFile("contact_sheet.png") &&
      !amvfxIsFrameFile("preview.png"));

// 1. Sequence job: stray pngs ignored, natural first frame,
//    source top/enabled, AO disabled guide, fps capped + named.
let dir = job({
  "manifest.json": JSON.stringify({passes: ["source", "ao"],
    frames: 2, fps: 9999, exports: {output_mode: "sequence",
    image_format: "png", fps: 9999}}),
  "source/frame_10000.png": "x", "source/frame_9999.png": "x",
  "source/contact_sheet.png": "stray", "source/aaa.png": "stray",
  "ao/frame_9999.png": "x", "ao/frame_10000.png": "x",
});
imported.length = 0; comps.length = 0;
let res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("import ok", res.indexOf("OK:") === 0, res);
check("natural first frame",
      imported[0].endsWith("frame_9999.png|seq"), imported.join(","));
check("fps capped named", res.indexOf("capped at 240") !== -1, res);
check("comp fps 240", comps[0].frameRate === 240, comps[0].frameRate);
let layers = comps[0]._layers;
check("source on top enabled",
      layers[0].name === "AMVFX_source" && layers[0].enabled &&
      !layers[0].guideLayer, JSON.stringify(layers.map(l => l.name)));
check("ao guide disabled",
      layers[1].name === "AMVFX_ao" && !layers[1].enabled &&
      layers[1].guideLayer);

// 2. Invalid manifest fps: fallback named in the result.
dir = job({
  "manifest.json": JSON.stringify({passes: ["source"], frames: 1,
    fps: "fast", exports: {output_mode: "sequence",
    image_format: "png", fps: "fast"}}),
  "source/frame_0000.png": "x",
});
res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
check("fps fallback named",
      res.indexOf("fps fallback: 24 fps from the first " +
                  "imported pass") !== -1, res);

// 3. No source pass: first pass is the enabled hero, not blank.
dir = job({
  "manifest.json": JSON.stringify({passes: ["depth", "ao"],
    frames: 1, exports: {output_mode: "sequence",
    image_format: "png", fps: 24}}),
  "depth/frame_0000.png": "x", "ao/frame_0000.png": "x",
});
comps.length = 0;
res = amvfxImportFolderJson(JSON.stringify({jobDir: dir}));
layers = comps[0]._layers;
check("no-source hero enabled",
      layers[0].name === "AMVFX_depth" && layers[0].enabled &&
      !layers[1].enabled && layers[1].guideLayer,
      JSON.stringify(layers.map(l => l.name)));

// 4. Relight comp: record-only null records ALL lights with x/y.
dir = job({
  "manifest.json": JSON.stringify({passes: ["source", "normal"],
    frames: 1, exports: {output_mode: "sequence",
    image_format: "png", fps: 24}}),
  "source/frame_0000.png": "x", "normal/frame_0000.png": "x",
});
comps.length = 0;
const settings = {lights: [
  {name: "key", enabled: true, azimuth: 315, elevation: 45,
   intensity: 1.6, color: "#ffd9a8"},
  {name: "fill", enabled: true, azimuth: 45, elevation: 20,
   intensity: 0.55, color: "#a8c8ff"},
  {name: "rim", enabled: false, azimuth: 180, elevation: 35,
   intensity: 1.1, color: "#ffffff"},
  {name: "back", enabled: true, azimuth: 90, elevation: -30,
   intensity: 0.8, color: "#ff88cc"}],
  exposure: 1.0, cel_steps: 3, glow_strength: 0.25};
res = amvfxImportRelightJson(
  JSON.stringify({jobDir: dir, settings}));
check("relight ok", res.indexOf("OK:") === 0, res);
check("record only in result",
      res.indexOf("record only") !== -1, res);
const ctrl = comps[0].nullLayer;
check("null labelled record only",
      ctrl.name.indexOf("record only") !== -1, ctrl.name);
const names = ctrl.effects.map(f => f.name);
for (const want of ["Key Azimuth (record only)",
                    "Fill Position x/y (record only)",
                    "Rim Enabled (record only)",
                    "Back Colour (record only)",
                    "Exposure (record only)"])
  check("control " + want, names.indexOf(want) !== -1,
        names.join(","));
const keyXY = ctrl.effects[names.indexOf(
  "Key Position x/y (record only)")].value;
check("key x from azimuth",
      Math.abs(keyXY[0] - 1000 * (0.5 + 0.42 *
        Math.sin(315 * Math.PI / 180))) < 0.01, keyXY);
check("key y from elevation",
      Math.abs(keyXY[1] - 500 * (0.5 - 0.42 *
        Math.sin(45 * Math.PI / 180))) < 0.01, keyXY);
const rimOn = ctrl.effects[names.indexOf(
  "Rim Enabled (record only)")].value;
check("rim enabled recorded", rimOn === 0, rimOn);

// 5. Relit layer aligns to the source layer in-point.
dir = job({
  "relight_settings.json": JSON.stringify(
    {output_mode: "sequence", image_format: "png", fps: 24}),
  "relit/frame_0000.png": "x", "relit/frame_0001.png": "x",
  "relit/contact_sheet.png": "stray",
});
const active = new CompItem("user comp", 1000, 500, 1, 10, 24);
active.layers.add({name: "AMVFX_source"});
active.layer(1).inPoint = 2.5;
app.project.activeItem = active;
imported.length = 0;
res = amvfxImportRelitJson(
  JSON.stringify({jobDir: dir, settings}));
check("relit ok", res.indexOf("OK:") === 0, res);
check("relit aligned note",
      res.indexOf("aligned to source in-point 2.5s") !== -1, res);
const relitLayer = active._layers.filter(
  l => l.name.indexOf("Relit") !== -1)[0];
check("relit startTime", relitLayer && relitLayer.startTime === 2.5,
      relitLayer && (relitLayer.name + " " + relitLayer.startTime));
console.log("HOST_HARNESS_OK");
"""


def test_cep_host_import_relight_truth_under_node():
    host_js = os.path.join(ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")
    r = subprocess.run(["node", "-e", HARNESS, host_js],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "HOST_HARNESS_OK" in r.stdout


def test_scriptui_and_cep_client_parity():
    for src in (HOST, PANEL):
        assert "amvfxNaturalCompare" in src
        assert "amvfxIsFrameFile" in src
        assert "guideLayer" in src
        assert "record only" in src
        assert "amvfxLightXY" in src
        assert "Position x/y" in src
        assert "Math.min(value, 240)" in src
        assert "fps fallback" in src
        assert "sourceLayer.inPoint" in src
        # Lexicographic sequence sort is gone.
        assert "a.name < b.name ? -1 : 1" not in src
        assert ".filter(" not in src  # ExtendScript is ES3
    # ScriptUI records the back light too, not just key/fill/rim.
    assert 'lightCtl("Back"' in PANEL
    assert 'lightCtl("Fill"' in PANEL
    # CEP client scan: frame_* only, natural sort.
    assert r"var SEQ_RE = /^frame_\d+\." in CLIENT
    assert ".sort(naturalCompare)" in CLIENT
    assert "record only" in CLIENT
    # CEP UI labels the null record-only before the click.
    assert "record-only controls" in INDEX
    assert "record only" in INDEX


def test_version_0_239_0_everywhere():
    assert open(os.path.join(ROOT, "VERSION")).read().strip() == \
        "0.258.0"
    from amvfx import __version__
    assert __version__ == "0.258.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.258.0" in open(os.path.join(ROOT, rel)).read(), rel
    assert "(0, 258, 0)" in open(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/"
              "__init__.py")).read()
    assert "## v0.238.0" in open(
        os.path.join(ROOT, "CHANGELOG.md")).read()


if __name__ == "__main__":
    test_cep_host_import_relight_truth_under_node()
    test_scriptui_and_cep_client_parity()
    print("AE import/relight controls truth: checks passed "
          "(version test needs the bump)")
