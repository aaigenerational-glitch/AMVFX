"""CEP relight drag fix + timeline-synced Stage/Relight (v0.305.0).

John 2026-12-24: relight circles "move away and don't actually
drag with the mouse"; Stage should pick character + plate from
the AE timeline and create a shadow from AE 3D lights or the
relight rig; relight + stage sync with comp layers (shape,
rotobrush, background changes show); comps as well as videos.

Drag math, host geometry/classification/insert order are
exercised in Node with mock AE objects. Real AE behaviour
(duplicate/moveAfter ordering, Fill/Blur indices, expression
evaluation) is John's machine -- never claimed here.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


CLIENT = _read("AE", "cep-extension", "client", "main.js")
HTML = _read("AE", "cep-extension", "client", "index.html")
HOST = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")


def _run_node(script):
    if not NODE:
        pytest.skip("node not available")
    env = dict(os.environ)
    tmp = os.path.join(ROOT, ".tmp-test")
    os.makedirs(tmp, exist_ok=True)
    env["TMPDIR"] = tmp
    proc = subprocess.run([NODE, "-e", script], capture_output=True,
                          text=True, timeout=60, env=env)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _client_helpers():
    start = CLIENT.index("function handlePos(light)")
    end = CLIENT.index("function renderHandles()")
    return CLIENT[start:end]


def test_drag_handle_tracks_pointer_one_to_one():
    """Handle centre == pointer minus grab offset at every step,
    front and back lights, several panel sizes/scales."""
    script = _client_helpers() + """
var out = {maxErr: 0, cases: 0};
[[315,45],[180,35],[90,20],[270,60],[0,0],[200,-30]].forEach(function (ae) {
  [[320,180],[640,360],[271,511],[1024,200]].forEach(function (sz) {
    var rect = {left: 37, top: 91, width: sz[0], height: sz[1]};
    var light = {azimuth: ae[0], elevation: ae[1]};
    var centre = handlePos(light);
    // Grab off-centre: 6px right, 4px down from handle centre.
    var grabX = rect.left + centre.x / 100 * rect.width + 6;
    var grabY = rect.top + centre.y / 100 * rect.height + 4;
    var grabPct = pointerPercent(grabX, grabY, rect);
    var offset = {x: grabPct.x - centre.x, y: grabPct.y - centre.y};
    for (var step = 1; step <= 10; step++) {
      var dirX = centre.x <= 50 ? 1 : -1;
      var dirY = centre.y <= 50 ? 1 : -1;
      var px = grabX + dirX * step * sz[0] * 0.012;
      var py = grabY + dirY * step * sz[1] * 0.01;
      var target = dragTargetPercent(pointerPercent(px, py, rect), offset);
      var next = lightFromHandlePos(target, light.azimuth);
      light.azimuth = Math.round(next.azimuth) % 360;
      light.elevation = Math.round(next.elevation);
      var pos = handlePos(light);
      // Expected centre in px: pointer minus the 6/4px grab offset.
      var errX = Math.abs(rect.left + pos.x / 100 * rect.width - (px - 6));
      var errY = Math.abs(rect.top + pos.y / 100 * rect.height - (py - 4));
      out.maxErr = Math.max(out.maxErr, errX, errY);
      out.cases++;
    }
  });
});
console.log(JSON.stringify(out));
"""
    result = _run_node(script)
    assert result["cases"] == 240
    # Within rounding of azimuth/elevation to whole degrees.
    assert result["maxErr"] < 6.0, result


def test_drag_no_jump_and_back_light_direction():
    script = _client_helpers() + """
var out = {};
// No movement = no change, every azimuth (old asin snap bug).
out.stable = [0, 90, 180, 270, 359].every(function (az) {
  var p = handlePos({azimuth: az, elevation: 30});
  var back = lightFromHandlePos(p, az);
  return Math.abs(((back.azimuth - az + 540) % 360) - 180) < 0.01;
});
// Back light dragged right: handle moves right, azimuth decreases
// through 180 (old relative drag moved it backwards/away).
var light = {azimuth: 180, elevation: 35};
var start = handlePos(light);
var next = lightFromHandlePos({x: start.x + 10, y: start.y}, 180);
out.backAz = next.azimuth;
out.backHandleX = handlePos({azimuth: next.azimuth,
                             elevation: 35}).x;
console.log(JSON.stringify(out));
"""
    result = _run_node(script)
    assert result["stable"] is True
    assert result["backAz"] < 180
    assert abs(result["backHandleX"] - 60) < 0.01


def test_comp_sync_ui_and_poll_contract():
    for kept in ('id="stageCompLayers"', 'id="stageCharLayer"',
                 'id="stagePlateLayer"', 'id="stageLightSource"',
                 'id="stageLightLayer"', 'id="stageCreateShadow"',
                 'id="relCompLayer"', 'id="relCompRelight"'):
        assert kept in HTML, kept
    assert "amvfxCompLayersJson" in CLIENT
    assert "amvfxCreateStageShadowJson" in CLIENT
    assert "amvfxSelectedLayerSourceJson" in CLIENT
    assert "3000" in CLIENT  # named poll cadence
    assert "aboveLayerIndex" in CLIENT
    # Honest limits named in the panel, not fake sync claims.
    assert "rotobrush" in HTML.lower()
    assert "precomposing" in HTML.lower()


def _host_harness(body):
    return """
var fs = require("fs");
var vm = require("vm");
var src = fs.readFileSync(%s, "utf8");
function AVLayer() {}
function TextLayer() {}
function ShapeLayer() {}
function CameraLayer() {}
function LightLayer() {}
function CompItem() {}
function FootageItem() {}
function SolidSource() {}
var sandbox = {console: console, AVLayer: AVLayer,
  TextLayer: TextLayer, ShapeLayer: ShapeLayer,
  CameraLayer: CameraLayer, LightLayer: LightLayer,
  CompItem: CompItem, FootageItem: FootageItem,
  SolidSource: SolidSource, JSON: JSON, Math: Math,
  app: {project: {activeItem: null}, effects: [],
        beginUndoGroup: function () {},
        endUndoGroup: function () {}}};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(src, sandbox);
%s
""" % (json.dumps(os.path.join(
        os.path.abspath(ROOT), "AE", "cep-extension", "host",
        "AMVFX_Host.jsx")), body)


def test_host_shadow_geometry_signs():
    body = """
var out = {};
var right = sandbox.amvfxRigShadowGeometry(90, 45, 1080);
var left = sandbox.amvfxRigShadowGeometry(270, 45, 1080);
var back = sandbox.amvfxRigShadowGeometry(180, 45, 1080);
var front = sandbox.amvfxRigShadowGeometry(0, 45, 1080);
var high = sandbox.amvfxRigShadowGeometry(90, 80, 1080);
var low = sandbox.amvfxRigShadowGeometry(90, 10, 1080);
out.rightShadowLeft = right.offsetX < 0;
out.leftShadowRight = left.offsetX > 0;
out.backTowardCamera = back.offsetY > 0;
out.frontAway = front.offsetY < 0;
out.higherShorter = Math.abs(high.offsetX) < Math.abs(low.offsetX);
console.log(JSON.stringify(out));
"""
    result = _run_node(_host_harness(body))
    assert all(result.values()), result


def test_host_layer_classification_and_list():
    body = """
function propGroup(items) {
  return {numProperties: items.length,
          property: function (i) { return items[i - 1] || null; }};
}
function mkLayer(Ctor, name, opts) {
  opts = opts || {};
  var layer = new Ctor();
  layer.name = name;
  layer.enabled = opts.enabled !== false;
  layer.threeDLayer = !!opts.threeD;
  layer.locked = false;
  layer.inPoint = 0; layer.outPoint = 5; layer.startTime = 0;
  layer.source = opts.source || null;
  layer.adjustmentLayer = !!opts.adjustment;
  layer.nullObject = !!opts.nullObject;
  layer.guideLayer = false;
  layer.property = function (match) {
    if (match === "ADBE Mask Parade")
      return propGroup(opts.masks || []);
    if (match === "ADBE Effect Parade")
      return propGroup(opts.effects || []);
    return null;
  };
  return layer;
}
function footage(dur, solid) {
  var item = new FootageItem();
  item.duration = dur; item.width = 1920; item.height = 1080;
  item.mainSource = solid ? new SolidSource() : {};
  return item;
}
var compSrc = new CompItem();
compSrc.duration = 5; compSrc.width = 1920; compSrc.height = 1080;
var layers = [
  mkLayer(LightLayer, "Key Light", {threeD: true}),
  mkLayer(AVLayer, "Character", {source: footage(5),
    effects: [{matchName: "ADBE Rotobrush",
               name: "Roto Brush & Refine Edge"}],
    masks: [{}]}),
  mkLayer(ShapeLayer, "Speed lines"),
  mkLayer(TextLayer, "Title"),
  mkLayer(AVLayer, "BG comp", {source: compSrc}),
  mkLayer(AVLayer, "Plate video", {source: footage(5)}),
  mkLayer(AVLayer, "Grade", {source: footage(0, true),
                              adjustment: true}),
  mkLayer(CameraLayer, "Camera")];
var comp = new CompItem();
comp.name = "Shot 1"; comp.width = 1920; comp.height = 1080;
comp.time = 1; comp.numLayers = layers.length;
comp.layer = function (i) { return layers[i - 1]; };
layers[1].selected = true; layers[5].selected = true;
comp.selectedLayers = [layers[1], layers[5]];
sandbox.app.project.activeItem = comp;
var res = sandbox.amvfxCompLayersJson("{}");
var payload = JSON.parse(res.slice(3));
console.log(JSON.stringify({
  kinds: payload.layers.map(function (l) { return l.kind; }),
  roto: payload.layers[1].rotobrush,
  mask: payload.layers[1].hasMask,
  selected: payload.layers.map(function (l) { return l.selected; }),
  comp: payload.comp}));
"""
    result = _run_node(_host_harness(body))
    assert result["kinds"] == ["light", "video", "shape", "text",
                               "comp", "video", "adjustment",
                               "camera"], result
    assert result["roto"] is True and result["mask"] is True
    assert result["selected"] == [False, True, False, False,
                                  False, True, False, False]
    assert result["comp"] == "Shot 1"


def test_host_shadow_insert_order_and_validation():
    body = """
function makeProp(value) {
  return {value: value, expression: "",
          valueAtTime: function () { return value; },
          setValue: function (v) { this.value = v; }};
}
var order = [];
function mkLayer(name, isLight) {
  var layer = new (isLight ? LightLayer : AVLayer)();
  layer.name = name; layer.enabled = true; layer.locked = false;
  layer.threeDLayer = !!isLight;
  layer.inPoint = 0.5; layer.outPoint = 4.5;
  layer.startTime = 0.5; layer.stretch = 100;
  layer.source = {width: 800, height: 1000, duration: 5};
  var props = {
    "ADBE Transform Group": {property: function (n) {
      return layer._t[n] || null; }},
    "ADBE Effect Parade": {numProperties: 0,
      property: function () { return null; },
      addProperty: function (match) {
        var fx = {name: match, property: function () {
          return makeProp(0); }};
        layer._fx.push(match); return fx; }},
    "ADBE Mask Parade": {numProperties: 0,
      property: function () { return null; }}};
  layer._t = {"ADBE Position": makeProp([960, 540, 0]),
              "ADBE Anchor Point": makeProp([400, 500]),
              "ADBE Scale": makeProp([100, 100]),
              "ADBE Rotate Z": makeProp(0),
              "ADBE Opacity": makeProp(100),
              "ADBE Skew": makeProp(0)};
  layer._fx = [];
  layer.property = function (match) { return props[match] || null; };
  layer.duplicate = function () {
    var copy = mkLayer(layer.name, isLight);
    copy._fx = layer._fx.slice();
    order.splice(order.indexOf(layer), 0, copy);
    return copy;
  };
  layer.moveAfter = function (other) {
    order.splice(order.indexOf(this), 1);
    order.splice(order.indexOf(other) + 1, 0, this);
  };
  layer.remove = function () {
    order.splice(order.indexOf(this), 1); };
  return layer;
}
var character = mkLayer("Character");
var plate = mkLayer("Plate");
order = [character, plate];
var comp = new CompItem();
comp.name = "Shot"; comp.width = 1920; comp.height = 1080;
comp.time = 1;
Object.defineProperty(comp, "numLayers",
  {get: function () { return order.length; }});
comp.layer = function (i) { return order[i - 1]; };
comp.selectedLayers = [character];
sandbox.app.project.activeItem = comp;
sandbox.app.effects = [
  {matchName: "ADBE Fill", displayName: "Fill"},
  {matchName: "ADBE Gaussian Blur 2",
   displayName: "Gaussian Blur"}];
var res = sandbox.amvfxCreateStageShadowJson(JSON.stringify({
  characterIndex: 1, plateIndex: 2, lightSource: "rig",
  rig: {azimuth: 90, elevation: 45, name: "key"},
  opacity: 0.55, softness: 12}));
var bad = sandbox.amvfxCreateStageShadowJson(JSON.stringify({
  characterIndex: 99, plateIndex: 2, lightSource: "rig",
  rig: {azimuth: 90, elevation: 45}}));
console.log(JSON.stringify({
  ok: res.indexOf("OK:") === 0,
  order: order.map(function (l) { return l.name; }),
  fx: order[1]._fx,
  badRejected: bad.indexOf("ERROR:") === 0,
  countAfterBad: order.length}));
"""
    result = _run_node(_host_harness(body))
    assert result["ok"] is True, result
    assert result["order"] == ["Character",
                               "AMVFX Shadow (Character)",
                               "Plate"], result
    assert "ADBE Fill" in result["fx"]
    assert result["badRejected"] is True
    assert result["countAfterBad"] == 3


def test_version_pins():
    assert _read("VERSION").strip() == "0.305.0"
    assert '__version__ = "0.305.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.305.0"' in _read("desktop", "package.json")
