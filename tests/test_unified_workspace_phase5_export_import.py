"""Unified Workspace Phase 5 (v0.307.0): export-pieces import.

The Phase 4 manifest was write-only for AE/Resolve (only
Fusion/Nuke consumed it) and the chain plan placed every piece
over the full export range. Now one conversion
(host_layout.pieces_to_timeline, mirrored in the CEP client,
the ScriptUI panel and the standalone Resolve script) turns
pieces into the amvfx-timeline document every host builder
already reads: chain pieces enabled bottom->top with
blend/opacity, composite/graded/pass/clean-plate guides below,
timing = layer window intersected with the export range with
in_frame offset into the piece media (piece frame 1 =
frame_range.start -- copying the original start/in would
double-trim). CEP gains the Export tab in desktop mode order;
Resolve gains --export-pieces and refuses export folders as
jobs by name. Mock/static only -- real AE/Resolve is John's
machine.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from amvfx import host_layout, timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


MANIFEST = {
    "kind": "amvfx-export-pieces", "schema": 1,
    "timeline": "shot01", "fps": 24.0, "width": 640,
    "height": 360, "frame_range": {"start": 48, "end": 95},
    "output_mode": "sequence",
    "pieces": [
        {"id": "composite", "name": "Composite",
         "kind": "composite", "group": "composite",
         "path": "composite/frame_%04d.png", "blend": "normal",
         "opacity": 100, "start_frame": 0, "in_frame": 0,
         "duration_frames": 96, "frames": 48},
        {"id": "layer-src", "name": "Source", "kind": "source",
         "group": "layers", "path": "layer-src/frame_%04d.png",
         "blend": "normal", "opacity": 100, "start_frame": 0,
         "in_frame": 0, "duration_frames": 96, "frames": 48},
        {"id": "layer-wash", "name": "Wash", "kind": "overlay",
         "group": "overlays",
         "path": "layer-wash/frame_%04d.png",
         "blend": "screen", "opacity": 40, "start_frame": 60,
         "in_frame": 12, "duration_frames": 24, "frames": 48},
        {"id": "pass-depth", "name": "Depth", "kind": "pass",
         "group": "passes", "path": "pass-depth/frame_%04d.png",
         "blend": "normal", "opacity": 100, "frames": 48},
        {"id": "evil", "name": "Evil", "kind": "source",
         "group": "layers",
         "path": "../evil/frame_%04d.png", "blend": "normal",
         "opacity": 100, "frames": 48},
    ],
    "warnings": [], "skipped": [],
    "audio": {"ok": False, "mode": "none",
              "note": "pieces are silent"},
}


@pytest.fixture()
def export_dir(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps(MANIFEST))
    for piece in MANIFEST["pieces"]:
        if "%04d" in piece["path"] and ".." not in piece["path"]:
            folder = tmp_path / piece["path"].split("/")[0]
            folder.mkdir(exist_ok=True)
            (folder / "frame_0001.png").write_bytes(b"png")
    return str(tmp_path)


def _layer_rows(tl):
    return [(layer["id"], layer["kind"], layer["media"],
             layer["start_frame"], layer["in_frame"],
             layer["duration_frames"], layer["guide"],
             layer["blend"], layer["opacity"])
            for layer in tl["layers"]]


EXPECTED = [
    ("composite", "pass", "composite", 48, 0, 48, True,
     "normal", 100.0),
    ("pass-depth", "pass", "pass-depth", 48, 0, 48, True,
     "normal", 100.0),
    ("layer-src", "source", "layer-src", 48, 0, 48, False,
     "normal", 100.0),
    # Window 60..84 inside export 48..96; in_frame is the
    # offset into piece media (60-48), NOT the original
    # in_frame 12 -- the piece already starts at frame 48.
    ("layer-wash", "source", "layer-wash", 60, 12, 24,
     False, "screen", 40.0),
]


def test_engine_conversion_order_timing_guides(export_dir):
    tl = host_layout.pieces_to_timeline(export_dir)
    assert _layer_rows(tl) == EXPECTED
    assert tl["frames"] == 96 and tl["fps"] == 24.0
    assert tl["job_dir"] == os.path.abspath(export_dir)
    assert timeline.validate_timeline(tl)["ok"]
    assert any("escapes the export folder" in w
               for w in tl["warnings"])
    assert any("silent" in w for w in tl["warnings"])


def test_engine_conversion_rejects_job_folder(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps(
        {"passes": ["source"], "exports": {}}))
    with pytest.raises(ValueError, match="export-pieces"):
        host_layout.pieces_to_timeline(str(tmp_path))


def test_chain_plan_window_timing_fusion_nuke(export_dir):
    chain = host_layout.manifest_chain_plan(export_dir)
    rows = {r["node"]: r for r in chain["rows"]}
    wash = rows["AMVFX_layer_wash"]
    assert (wash["start_frame"], wash["in_frame"],
            wash["duration_frames"]) == (60, 13, 24)
    assert rows["AMVFX_evil"]["pattern"] is None
    assert rows["AMVFX_evil"]["passthrough"]
    fusion = host_layout.fusion_setting_from_manifest(export_dir)
    assert "GlobalIn = Input { Value = 60 }" in fusion
    assert "TrimIn = Input { Value = 13 }" in fusion
    nuke = host_layout.nuke_script_from_manifest(export_dir)
    assert "first 13" in nuke and "last 36" in nuke
    # Media frame 13 shows at timeline 60: frame-47.
    assert 'frame "frame-47"' in nuke


def test_cli_import_pieces(export_dir, tmp_path):
    out = tmp_path / "amvfx_timeline.json"
    proc = subprocess.run(
        [sys.executable, "-m", "amvfx", "timeline",
         "import-pieces", export_dir, "-o", str(out)],
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["layers"] == [row[0] for row in EXPECTED]
    tl = json.loads(out.read_text())
    assert _layer_rows(tl) == EXPECTED


def _node_convert(block, manifest, export_dir):
    script = block + """
var manifest = JSON.parse(process.argv[1]);
var tl = CONVERT(manifest, process.argv[2]);
console.log(JSON.stringify(tl.layers.map(function (l) {
  return [l.id, l.kind, l.media, l.start_frame, l.in_frame,
          l.duration_frames, l.guide, l.blend, l.opacity];
})));
"""
    proc = subprocess.run(
        ["node", "-e", script, json.dumps(manifest), export_dir],
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return [tuple(row) for row in json.loads(proc.stdout)]


def test_cep_converter_parity(export_dir):
    js = _read("AE", "cep-extension", "client", "main.js")
    block = js[js.index("var EXPORT_CHAIN_KINDS"):
               js.index("function readExportManifest")]
    block = block.replace("function exportPiecesToTimeline",
                          "function CONVERT")
    assert _node_convert(block, MANIFEST, export_dir) == EXPECTED
    html = _read("AE", "cep-extension", "client", "index.html")
    for kept in ('id="tab-export"', 'id="exportDir"',
                 'id="pickExport"', 'id="importPieces"',
                 'id="exportPieceList"'):
        assert kept in html
    # Timeline tab names an export folder instead of scanning
    # it as an empty job.
    assert "is an export-pieces folder, not a job" in js
    assert 'showTab("export")' in js


def test_scriptui_converter_parity(export_dir):
    panel = _read("AE", "AMVFX_Panel.jsx")
    start = panel.index("function amvfxPiecesToTimeline")
    depth, end = 0, start
    for i in range(panel.index("{", start), len(panel)):
        if panel[i] == "{":
            depth += 1
        elif panel[i] == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    block = panel[start:end].replace(
        "function amvfxPiecesToTimeline", "function CONVERT")
    assert _node_convert(block, MANIFEST, export_dir) == EXPECTED
    assert '"Import export pieces folder into comp"' in panel
    assert "Export / Library / Customize" in panel


def _resolve_module():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resolve_converter_parity_and_guard(export_dir):
    mod = _resolve_module()
    tl = mod.pieces_to_timeline(export_dir)
    assert _layer_rows(tl) == EXPECTED
    plan = mod.timeline_to_resolve_plan(tl)
    wash = [r for r in plan["tracks"]
            if r["id"] == "layer-wash"][0]
    assert wash["record_frame"] == 60
    assert wash["start_frame"] == 12
    assert wash["end_frame"] == 35
    assert wash["composite_mode_name"] == "COMPOSITE_SCREEN"
    # Export folder as a job: named refusal, no legacy scan.
    job_plan = mod.job_import_plan(export_dir)
    assert job_plan["items"] == []
    assert "--export-pieces" in job_plan["problems"][0]
    parsed = mod._parse_args_v2(
        ["--export-pieces", export_dir, "--fusion"])
    assert parsed["export_pieces"] == export_dir
    assert parsed["fusion"] and not parsed["unknown"]


def test_version_coherence():
    assert _read("VERSION").strip() == "0.307.0"
    from amvfx import __version__
    assert __version__ == "0.307.0"
    assert '"version": "0.307.0"' in _read(
        "desktop", "package.json")
