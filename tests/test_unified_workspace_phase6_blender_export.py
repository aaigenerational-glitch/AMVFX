"""Unified Workspace Phase 6 (v0.313.0): Blender Export section.

The Blender route for export pieces was CLI convert-then-
Timeline-Stacks. Now the add-on's Export section (desktop mode
order Generate/Relight/Stage/Color/Timeline/Export at host
scale) picks the export folder, summarises its pieces and
imports it directly as a VSE stack or compositor chain. The
add-on is standalone in Blender, so the conversion is embedded
bpy-free and parity-tested against
host_layout.pieces_to_timeline on synthetic manifests: chain
enabled bottom->top with blend/opacity, composite/graded/pass/
clean-plate guides below, layer-window timing intersected with
the export range + in_frame offset, path-escape refusal,
unknown blend -> normal named, composite fallback base.
Mock/static only -- real Blender import is John's machine gate
(WIP - experimental, may not work yet).
"""
import importlib.util
import json
import os
import types

import pytest

from amvfx import host_layout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def addon():
    spec = importlib.util.spec_from_file_location(
        "amvfx_blender_export_phase6", os.path.join(
            ROOT, "Blender Export", "amvfx_blender_export",
            "__init__.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MANIFEST = {
    "kind": "amvfx-export-pieces", "schema": 1,
    "timeline": "shot01", "fps": 24.0, "width": 640,
    "height": 360, "frame_range": {"start": 48, "end": 95},
    "output_mode": "sequence",
    "pieces": [
        {"id": "composite", "name": "Composite",
         "kind": "composite", "group": "composite",
         "path": "composite/frame_%04d.png", "blend": "normal",
         "opacity": 100, "frames": 48},
        {"id": "layer-src", "name": "Source", "kind": "source",
         "group": "layers", "path": "layer-src/frame_%04d.png",
         "blend": "normal", "opacity": 100, "start_frame": 0,
         "in_frame": 0, "duration_frames": 96, "frames": 48},
        {"id": "layer-wash", "name": "Wash", "kind": "overlay",
         "group": "overlays",
         "path": "layer-wash/frame_%04d.png",
         "blend": "screen", "opacity": 40, "start_frame": 60,
         "in_frame": 12, "duration_frames": 24, "frames": 48},
        {"id": "layer-odd", "name": "Odd", "kind": "source",
         "group": "layers", "path": "layer-odd/frame_%04d.png",
         "blend": "vivid_warp", "opacity": 250,
         "start_frame": 48, "duration_frames": 48, "frames": 48},
        {"id": "layer-late", "name": "Late", "kind": "source",
         "group": "layers", "path": "layer-late/frame_%04d.png",
         "blend": "normal", "opacity": 100,
         "start_frame": 200, "duration_frames": 10,
         "frames": 48},
        {"id": "pass-depth", "name": "Depth", "kind": "pass",
         "group": "passes", "path": "pass-depth/frame_%04d.png",
         "blend": "normal", "opacity": 100, "frames": 48},
        {"id": "clean-plate", "name": "Clean Plate",
         "kind": "clean_plate", "group": "clean_plate",
         "path": "clean-plate/frame_%04d.png",
         "blend": "normal", "opacity": 100, "frames": 48},
        {"id": "evil", "name": "Evil", "kind": "source",
         "group": "layers",
         "path": "../evil/frame_%04d.png", "blend": "normal",
         "opacity": 100, "frames": 48},
    ],
    "warnings": ["manifest warning"],
    "skipped": [{"piece": "graded", "reason": "no grade"}],
    "audio": {"ok": False, "mode": "none",
              "note": "pieces are silent"},
}


def _write_export(tmp_path, manifest=MANIFEST):
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    for piece in manifest["pieces"]:
        path = piece["path"]
        if ".." in path:
            continue
        if "%04d" in path:
            folder = tmp_path / path.split("/")[0]
            folder.mkdir(exist_ok=True)
            for n in (1, 2):
                (folder / f"frame_{n:04d}.png").write_bytes(b"png")
        else:
            (tmp_path / path).write_bytes(b"movie")
    return str(tmp_path)


@pytest.fixture()
def export_dir(tmp_path):
    return _write_export(tmp_path)


def test_conversion_parity_with_host_layout(addon, export_dir):
    mine = addon.export_pieces_to_timeline(export_dir)
    theirs = host_layout.pieces_to_timeline(export_dir)
    assert mine == theirs
    rows = [(layer["id"], layer["start_frame"],
             layer["in_frame"], layer["duration_frames"],
             layer["guide"], layer["blend"], layer["opacity"])
            for layer in mine["layers"]]
    # Guides below in manifest order, then chain bottom->top;
    # wash window 60..84 intersected, in_frame = 60-48 offset
    # into piece media; odd blend named -> normal, opacity
    # clamped; late window outside range demoted to guide;
    # evil escape refused (absent, named in warnings).
    assert rows == [
        ("composite", 48, 0, 48, True, "normal", 100.0),
        ("pass-depth", 48, 0, 48, True, "normal", 100.0),
        ("clean-plate", 48, 0, 48, True, "normal", 100.0),
        ("layer-src", 48, 0, 48, False, "normal", 100.0),
        ("layer-wash", 60, 12, 24, False, "screen", 40.0),
        ("layer-odd", 48, 0, 48, False, "normal", 100.0),
        ("layer-late", 48, 0, 48, True, "normal", 100.0),
    ]
    warnings = "\n".join(mine["warnings"])
    assert "escapes the export folder" in warnings
    assert "unknown blend 'vivid_warp'; normal" in warnings
    assert "layer window lies outside the export range" in warnings
    assert "skipped graded: no grade" in warnings
    assert "pieces are silent" in warnings


def test_conversion_fallback_composite_base(addon, tmp_path):
    manifest = dict(MANIFEST, pieces=[
        {"id": "pass-depth", "name": "Depth", "kind": "pass",
         "group": "passes", "path": "pass-depth/frame_%04d.png",
         "blend": "normal", "opacity": 100, "frames": 48},
        {"id": "composite", "name": "Composite",
         "kind": "composite", "group": "composite",
         "path": "composite.mp4", "blend": "normal",
         "opacity": 100, "frames": 48},
    ])
    folder = _write_export(tmp_path, manifest)
    mine = addon.export_pieces_to_timeline(folder)
    assert mine == host_layout.pieces_to_timeline(folder)
    enabled = [layer["id"] for layer in mine["layers"]
               if layer["enabled"]]
    assert enabled == ["composite"]  # fallback base, video piece
    assert mine["layers"][-1]["media"] == "composite.mp4"


def test_conversion_rejects_non_pieces_folder(addon, tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps(
        {"passes": ["source"], "exports": {}}))
    with pytest.raises(ValueError, match="export-pieces"):
        addon.export_pieces_to_timeline(str(tmp_path))
    with pytest.raises(ValueError, match="export-pieces"):
        addon.export_pieces_summary(str(tmp_path))


def test_summary_groups_chain_guides_warnings(addon, export_dir):
    summary = addon.export_pieces_summary(export_dir)
    assert summary["name"] == "shot01"
    assert summary["fps"] == 24.0
    assert (summary["frame_start"], summary["frame_end"]) == (48, 95)
    assert summary["chain"] == 3 and summary["guides"] == 4
    assert summary["groups"] == {
        "composite": 1, "layers": 4, "overlays": 1,
        "passes": 1, "clean_plate": 1}
    lines = "\n".join(summary["lines"])
    assert "shot01: 7 piece(s) (3 chain, 4 guide)" in lines
    assert "24 fps, frames 48-95, 640x360" in lines
    assert "Groups: composite 1, layers 4, overlays 1" in lines
    assert "Warning:" in lines
    assert "more warnings" in lines  # capped, remainder named


# ------------------------------------------------------------------
# Mock-bpy builds (pattern: tests/test_host_parity.py)
class _Sock:
    def __init__(self, name):
        self.name = name
        self.default_value = None


class _SockColl:
    def __init__(self, names=()):
        self._d = {n: _Sock(n) for n in names}

    def get(self, name, default=None):
        return self._d.get(name, default)

    def __iter__(self):
        return iter(self._d.values())


class _Node:
    def __init__(self, kind):
        self.type = kind
        self.name = kind
        self.label = ""
        self.location = (0, 0)
        self.mute = False
        self.image = None
        self.clip = None
        self.blend_type = None
        self.image_user = types.SimpleNamespace(
            frame_duration=1, frame_start=1, frame_offset=0,
            use_auto_refresh=False)
        self.inputs = _SockColl(
            ("Image", "Fac", "Background", "Foreground"))
        self.outputs = _SockColl(("Image",))


class _Nodes:
    def __init__(self):
        self.items = []

    def new(self, kind):
        node = _Node(kind)
        self.items.append(node)
        return node

    def __iter__(self):
        return iter(self.items)


class _Tree:
    def __init__(self, name):
        self.name = name
        self.nodes = _Nodes()
        self.links = types.SimpleNamespace(
            new=lambda a, b: None)


class _Strip:
    def __init__(self, name, channel, start, kind):
        self.name = name
        self.channel = channel
        self.frame_start = start
        self.kind = kind
        self.elements = []


class _Sequences:
    def __init__(self):
        self.strips = []

    def _add(self, name, channel, start, kind):
        strip = _Strip(name, channel, start, kind)
        self.strips.append(strip)
        return strip

    def new_movie(self, name, path, channel, start):
        return self._add(name, channel, start, "MOVIE")

    def new_image(self, name, path, channel, start):
        return self._add(name, channel, start, "IMAGE")

    def new_effect(self, name, effect, channel, start,
                   frame_end=None):
        return self._add(name, channel, start, effect)


class _Scene:
    def __init__(self, name):
        self.name = name
        self.render = types.SimpleNamespace(
            fps=24, fps_base=1.0, resolution_x=0,
            resolution_y=0, resolution_percentage=100)
        self.frame_start = self.frame_end = 1
        self.frame_current = 1
        self.sequence_editor = None
        self.compositing_node_group = None
        self.amvfx = types.SimpleNamespace(
            job_dir="", timeline_json_path="", library_entry="",
            export_pieces_dir="")

    def sequence_editor_create(self):
        self.sequence_editor = types.SimpleNamespace(
            sequences=_Sequences())


class _Scenes:
    def __init__(self):
        self._d = {}

    def get(self, name):
        return self._d.get(name)

    def new(self, name):
        scene = _Scene(name)
        self._d[name] = scene
        return scene


def _stub_bpy(addon, export_dir):
    scenes = _Scenes()
    home = scenes.new("Scene")
    home.amvfx.export_pieces_dir = export_dir
    fake = types.SimpleNamespace(
        data=types.SimpleNamespace(
            scenes=scenes,
            images=types.SimpleNamespace(
                load=lambda path: types.SimpleNamespace(
                    filepath=path, source="FILE")),
            movieclips=types.SimpleNamespace(
                load=lambda path: types.SimpleNamespace(
                    filepath=path)),
            node_groups=types.SimpleNamespace(
                new=lambda name, kind: _Tree(name))),
        path=types.SimpleNamespace(abspath=lambda p: p))
    context = types.SimpleNamespace(
        scene=home,
        window=types.SimpleNamespace(scene=home))
    return fake, context, scenes


def test_mock_bpy_vse_import_and_reimport_sibling(
        addon, export_dir):
    fake, context, scenes = _stub_bpy(addon, export_dir)
    old = addon.bpy
    addon.bpy = fake
    try:
        scene, msg = addon.build_export_pieces_vse(context)
        assert scene is not None
        assert "WIP - experimental, may not work yet" in msg
        assert "escapes the export folder" in msg  # warnings
        strips = scene.sequence_editor.sequences.strips
        assert [s.name for s in strips] == [
            "Composite", "Depth", "Clean Plate", "Source",
            "Wash", "Odd", "Late"]
        assert [s.channel for s in strips] == [1, 2, 3, 4, 5, 6, 7]
        # Guides muted below, chain enabled above.
        assert [s.mute for s in strips] == [
            True, True, True, False, False, False, True]
        wash = strips[4]
        assert wash.frame_start == 61  # timeline 60, 1-based
        assert wash.frame_offset_start == 12
        assert wash.frame_final_duration == 24
        assert wash.blend_type == "SCREEN"
        assert wash.blend_alpha == 0.4
        assert scene.render.fps == 24
        assert scene.render.resolution_x == 640
        # Re-import: sibling scene, first stack untouched.
        scene2, msg2 = addon.build_export_pieces_vse(context)
        assert scene2.name == scene.name + "_2"
        assert "never clobbers" in msg2
        assert len(scene.sequence_editor.sequences.strips) == 7
        # No folder picked: named refusal, no scene built.
        context.scene.amvfx.export_pieces_dir = ""
        scene3, msg3 = addon.build_export_pieces_vse(context)
        assert scene3 is None and "No export pieces folder" in msg3
    finally:
        addon.bpy = old


def test_mock_bpy_compositor_import(addon, export_dir):
    fake, context, _scenes = _stub_bpy(addon, export_dir)
    old = addon.bpy
    addon.bpy = fake
    try:
        scene, msg = addon.build_export_pieces_compositor(context)
        assert scene is not None
        assert "WIP - experimental, may not work yet" in msg
        tree = scene.compositing_node_group
        names = [n.name for n in tree.nodes.items]
        assert "AMVFX_TL_Viewer" in names
        assert "AMVFX_TL_Output" in names
        merges = [n for n in tree.nodes.items
                  if n.name.startswith("AMVFX_TL_Merge")]
        # 3 chain pieces -> base + 2 merges (screen Mix + normal
        # AlphaOver); guides muted/labelled, unwired.
        assert len(merges) == 2
        guides = [n for n in tree.nodes.items
                  if n.label.startswith("GUIDE")]
        assert len(guides) == 4
        assert all(n.mute for n in guides)
    finally:
        addon.bpy = old


def test_panel_export_section_order_and_wip(addon):
    src = _read("Blender Export", "amvfx_blender_export",
                "__init__.py")
    draw = src[src.index("class AMVFX_PT_panel"):]
    draw = draw[:draw.index("# Timeline parity")]
    order = [draw.index('text="Generate"'),
             draw.index('text="Relight — Scene Planning Lights"'),
             draw.index('text="Stage"'),
             draw.index('text="Color — Z-Depth Displacement"'),
             draw.index('text="Timeline — Stacks (WIP)"'),
             draw.index('text="Export — Pieces Import (WIP)"')]
    assert order == sorted(order)
    assert "WIP - experimental, may not work yet" in draw
    assert '"export_pieces_dir"' in draw
    assert "export_pieces_summary(" in draw
    assert '"amvfx.import_export_pieces_vse"' in draw
    assert '"amvfx.import_export_pieces_compositor"' in draw
    # Every pre-existing section/operator still in the panel.
    for token in ('"Job Status"', '"amvfx.build_everything"',
                   '"amvfx.build_plate"',
                   '"amvfx.add_exr_compositor"',
                   '"amvfx.build_vse_stack"',
                   '"amvfx.build_compositor_stack"',
                   '"amvfx.list_timeline_library"',
                   'stage_box.operator("amvfx.build_plate"'):
        assert token in draw, token
    assert addon.AMVFX_OT_import_export_pieces_vse.bl_idname == \
        "amvfx.import_export_pieces_vse"
    assert addon.AMVFX_OT_import_export_pieces_compositor \
        .bl_idname == "amvfx.import_export_pieces_compositor"
    assert addon.AMVFX_OT_import_export_pieces_vse in addon.classes
    assert addon.AMVFX_OT_import_export_pieces_compositor \
        in addon.classes
    for cls in (addon.AMVFX_OT_import_export_pieces_vse,
                addon.AMVFX_OT_import_export_pieces_compositor):
        assert "WIP - experimental, may not work yet" in \
            cls.bl_description
        assert "(WIP)" in cls.bl_label


def test_version_coherence():
    assert _read("VERSION").strip() == "0.321.0"
    from amvfx import __version__
    assert __version__ == "0.321.0"
    assert '"version": "0.321.0"' in _read(
        "desktop", "package.json")
    assert 'version = "0.321.0"' in _read(
        "Blender Export", "amvfx_blender_export",
        "blender_manifest.toml")
    assert '"version": (0, 321, 0)' in _read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
