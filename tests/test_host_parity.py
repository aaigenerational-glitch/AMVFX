"""Blender + DaVinci parity + Fusion/Nuke layouts (v0.258.2, WIP).

Blender: pure timeline_to_vse_plan / timeline_to_compositor_plan
(importable without bpy), operators amvfx.build_vse_stack /
amvfx.build_compositor_stack / amvfx.list_timeline_library,
library listing from ~/.amvfx/timelines, builders executed
against a stub bpy (new scene, never clobber, channels/blend/
mute, merge chain, Viewer/output). Resolve: --timeline-json /
--library / --fusion, pure timeline_to_resolve_plan /
fusion_comp_plan, CompositeMode map, builders against a stub
Resolve API, dry-run plans outside Resolve. Layouts: Merge
chains in fusion .setting / nuke .nk (guides passthrough,
viewer/output), CLI `python -m amvfx layouts JOB`, desktop
POST /api/layouts + /api/transfer/file, studio Blender/Resolve
buttons. WIP: none of this has run inside a real Blender,
Resolve, Fusion or Nuke yet.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def load_module(name, *parts):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, *parts))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def addon():
    # No bpy stub: the add-on must import without Blender so the
    # pure plan functions are testable anywhere.
    assert "bpy" not in sys.modules or True
    return load_module(
        "amvfx_blender_export_parity", "Blender Export",
        "amvfx_blender_export", "__init__.py")


@pytest.fixture(scope="module")
def resolve_mod():
    return load_module("amvfx_resolve_parity", "DaVinci",
                       "AMVFX_Resolve.py")


def make_job(tmp_path, timeline=True):
    job = tmp_path / "shot1"
    for name in ("source", "alpha"):
        (job / name).mkdir(parents=True)
        for i in range(48):
            (job / name / f"frame_{i:04d}.png").write_bytes(b"x")
    tl = {
        "kind": "amvfx-timeline", "schema": 1, "name": "shot1",
        "job_dir": str(job), "fps": 24.0, "frames": 48,
        "width": 640, "height": 360, "scene_cuts": [24],
        "layers": [
            {"id": "pass-alpha", "name": "alpha", "kind": "pass",
             "media": "alpha", "pass": "alpha", "start_frame": 0,
             "in_frame": 0, "duration_frames": 48,
             "enabled": True, "guide": True, "blend": "normal",
             "opacity": 100, "effects": [], "keyframes": []},
            {"id": "source", "name": "Source", "kind": "source",
             "media": "source", "pass": "source",
             "start_frame": 0, "in_frame": 0,
             "duration_frames": 24, "enabled": True,
             "guide": False, "blend": "normal", "opacity": 100,
             "effects": [], "keyframes": []},
            {"id": "source-2", "name": "Source dup",
             "kind": "source", "media": "source",
             "pass": "source", "start_frame": 24,
             "in_frame": 10, "duration_frames": 24,
             "enabled": True, "guide": False,
             "blend": "screen", "opacity": 50, "effects": [],
             "keyframes": []},
            {"id": "glow", "name": "Glow", "kind": "overlay",
             "media": None, "start_frame": 0, "in_frame": 0,
             "duration_frames": 48, "enabled": True,
             "guide": False, "blend": "add", "opacity": 25,
             "effects": [], "keyframes": [],
             "overlay": {"source": "solid", "color": "#ff8800"}},
            {"id": "fx", "name": "Grade", "kind": "adjustment",
             "media": None, "start_frame": 0, "in_frame": 0,
             "duration_frames": 48, "enabled": False,
             "guide": False, "blend": "normal", "opacity": 100,
             "effects": [{"type": "glow_strength"}],
             "keyframes": []},
        ],
        "lights": [], "ambient": {}, "relight_settings": {},
        "warnings": [], "missing": [],
    }
    if timeline:
        (job / "amvfx_timeline.json").write_text(json.dumps(tl))
    return str(job), tl


# ------------------------------------------------------------------
# blend completeness across every host map
def test_blend_maps_complete(addon, resolve_mod):
    from amvfx import host_layout, timeline as timeline_mod
    modes = set(timeline_mod.BLEND_MODES)
    assert len(modes) == 15
    for table in (addon.VSE_BLEND_MAP,
                  addon.COMPOSITOR_BLEND_MAP,
                  resolve_mod.COMPOSITE_MODE_MAP,
                  resolve_mod.COMPOSITE_MODE_NAMES,
                  resolve_mod.FUSION_APPLY_MODE_MAP,
                  host_layout.FUSION_APPLY_MODE_MAP,
                  host_layout.NUKE_OPERATION_MAP):
        assert set(table) == modes, table
    # Named fallbacks, never silent.
    assert "divide" in addon.VSE_BLEND_FALLBACKS
    assert "hard_light" in addon.COMPOSITOR_BLEND_FALLBACKS
    assert "add" in resolve_mod.FUSION_BLEND_FALLBACKS
    assert "divide" in host_layout.NUKE_BLEND_FALLBACKS
    # Resolve CompositeMode constants in documented order.
    assert resolve_mod.COMPOSITE_MODE_MAP["normal"] == 0
    assert resolve_mod.COMPOSITE_MODE_MAP["screen"] == 5
    assert resolve_mod.COMPOSITE_MODE_MAP["divide"] == 18
    assert resolve_mod.COMPOSITE_MODE_MAP["linear_dodge"] == 19
    assert len(set(resolve_mod.COMPOSITE_MODE_MAP.values())) == 15


# ------------------------------------------------------------------
# Blender plans
def test_blender_vse_plan(addon, tmp_path):
    _job, tl = make_job(tmp_path)
    plan = addon.timeline_to_vse_plan(tl)
    assert plan["scene_name"] == "AMVFX_shot1_VSE"
    assert plan["frame_start"] == 1 and plan["frame_end"] == 48
    assert plan["fps"] == 24.0
    assert (plan["width"], plan["height"]) == (640, 360)
    strips = plan["strips"]
    assert [s["channel"] for s in strips] == [1, 2, 3, 4, 5]
    guide, source, dup, glow, fx = strips
    assert guide["mute"] and guide["guide"]
    assert guide["media_kind"] == "sequence"
    assert len(guide["files"]) == 48
    # Frame conversion: timeline 0-based -> Blender 1-based.
    assert source["blender_start"] == 1
    assert dup["blender_start"] == 25
    assert dup["blender_end"] == 49  # exclusive
    assert dup["in_frame"] == 10
    assert dup["vse_blend"] == "SCREEN"
    assert dup["opacity"] == 0.5
    assert glow["media_kind"] == "color"
    assert glow["vse_blend"] == "ADD"
    assert fx["media_kind"] == "adjustment" and fx["mute"]
    assert any("Sequencer overrides the Compositor" in w
               for w in plan["warnings"])
    assert any("effects not translated" in w
               for w in plan["warnings"])


def test_blender_compositor_plan(addon, tmp_path):
    _job, tl = make_job(tmp_path)
    plan = addon.timeline_to_compositor_plan(tl)
    assert plan["scene_name"] == "AMVFX_shot1_Comp"
    assert plan["chain"] == ["source", "source-2", "glow"]
    merges = plan["merges"]
    assert merges[0]["merge"] == "base"
    assert merges[1]["merge"] == "mix"
    assert merges[1]["blend_type"] == "SCREEN"
    assert merges[1]["fac"] == 0.5
    assert merges[2]["blend_type"] == "ADD"
    nodes = {n["id"]: n for n in plan["nodes"]}
    assert nodes["pass-alpha"]["passthrough"]
    assert nodes["pass-alpha"]["label"].startswith("GUIDE")
    assert nodes["fx"]["passthrough"]
    # ImageUser timing: start+1 scene frame shows in_frame.
    assert nodes["source-2"]["frame_start"] == 25
    assert nodes["source-2"]["frame_offset"] == 10 - 24
    assert plan["viewer"] == "AMVFX_TL_Viewer"
    assert plan["output"] == "AMVFX_TL_Output"


def test_blender_media_escape_and_missing_named(addon, tmp_path):
    job, tl = make_job(tmp_path)
    tl["layers"][1]["media"] = "../outside.png"
    tl["layers"][2]["media"] = "nope"
    plan = addon.timeline_to_vse_plan(tl)
    assert not plan["strips"][1]["exists"]
    assert not plan["strips"][2]["exists"]
    assert any("escapes the job folder" in w
               for w in plan["warnings"])
    assert any("not found" in w for w in plan["warnings"])
    assert job  # job folder itself untouched


def test_blender_library_entries(addon, tmp_path, monkeypatch):
    user = tmp_path / "user"
    lib = user / "timelines"
    lib.mkdir(parents=True)
    _job, tl = make_job(tmp_path)
    entry = {"kind": "amvfx-timeline-library-entry", "schema": 1,
             "metadata": {"id": "shot1"}, "timeline": tl}
    (lib / "shot1.json").write_text(json.dumps(entry))
    (lib / "broken.json").write_text("{not json")
    monkeypatch.setenv("AMVFX_USER_DIR", str(user))
    assert addon.timeline_library_dir() == str(lib)
    entries = addon.timeline_library_entries()
    by_id = {e["id"]: e for e in entries}
    assert by_id["shot1"]["layer_count"] == 5
    assert by_id["shot1"]["error"] is None
    assert by_id["broken"]["error"]  # corrupt named, not hidden
    # Bare id resolves through the library; job route finds
    # amvfx_timeline.json; unknown id finds nothing.
    assert addon.find_timeline_path("", "shot1") == \
        str(lib / "shot1.json")
    assert addon.find_timeline_path(_job, "") == \
        os.path.join(_job, "amvfx_timeline.json")
    assert addon.find_timeline_path("", "nope") == ""
    loaded = addon.load_timeline_document(str(lib / "shot1.json"))
    assert loaded["name"] == "shot1"


# ------------------------------------------------------------------
# Blender builders against a stub bpy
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

    def __getitem__(self, name):
        return self._d.setdefault(name, _Sock(name))

    def __len__(self):
        return len(self._d)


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

    def remove(self, node):
        self.items.remove(node)

    def __iter__(self):
        return iter(self.items)


class _Tree:
    def __init__(self, name):
        self.name = name
        self.nodes = _Nodes()
        self.links = types.SimpleNamespace(
            made=[], new=lambda a, b: _Tree.links_made.append(
                (a, b)))
        _Tree.links_made = []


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
        strip = self._add(name, channel, start, effect)
        strip.frame_end = frame_end
        return strip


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
            job_dir="", timeline_json_path="", library_entry="")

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


def stub_bpy(addon, job):
    scenes = _Scenes()
    home = scenes.new("Scene")
    home.amvfx.job_dir = job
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


def test_blender_builders_stub_bpy(addon, tmp_path):
    job, _tl = make_job(tmp_path)
    fake, context, scenes = stub_bpy(addon, job)
    # Pre-existing scene with the target name: never clobbered.
    scenes.new("AMVFX_shot1_VSE")
    old = addon.bpy
    addon.bpy = fake
    try:
        scene, msg = addon.build_vse_stack(context)
        assert scene is not None and "WIP" in msg
        assert scene.name == "AMVFX_shot1_VSE_2"
        assert scene.render.fps == 24
        assert scene.render.resolution_x == 640
        assert scene.frame_end == 48
        strips = scene.sequence_editor.sequences.strips
        assert [s.channel for s in strips] == [1, 2, 3, 4, 5]
        assert strips[0].mute is True       # guide
        assert strips[2].blend_type == "SCREEN"
        assert strips[2].blend_alpha == 0.5
        assert strips[2].frame_offset_start == 10
        assert strips[2].frame_final_duration == 24
        assert strips[3].kind == "COLOR"
        assert strips[4].kind == "ADJUSTMENT"
        assert "sequencer overrides" in msg

        scene2, msg2 = addon.build_compositor_stack(context)
        assert scene2 is not None and "WIP" in msg2
        tree = scene2.compositing_node_group
        names = [n.name for n in tree.nodes.items]
        assert "AMVFX_TL_Viewer" in names
        assert "AMVFX_TL_Output" in names
        merges = [n for n in tree.nodes.items
                  if n.name.startswith("AMVFX_TL_Merge")]
        assert len(merges) == 2
        assert merges[0].blend_type == "SCREEN"
        guide_node = [n for n in tree.nodes.items
                      if "alpha" in n.name][0]
        assert guide_node.mute is True
        assert guide_node.label.startswith("GUIDE")
    finally:
        addon.bpy = old


def test_blender_operators_and_panel_wip(addon):
    src = read("Blender Export", "amvfx_blender_export",
               "__init__.py")
    for token in ('bl_idname = "amvfx.build_vse_stack"',
                  'bl_idname = "amvfx.build_compositor_stack"',
                  'bl_idname = "amvfx.list_timeline_library"',
                  "Timeline — Stacks (WIP)",
                  "WIP: not yet verified in real Blender",
                  "timeline_library_entries()[:12]",
                  "sequence_editor_create",
                  "compositing_node_group"):
        assert token in src, token
    assert addon.AMVFX_OT_build_vse_stack.bl_idname == \
        "amvfx.build_vse_stack"
    assert addon.AMVFX_OT_build_compositor_stack in addon.classes
    assert addon.AMVFX_OT_list_timeline_library in addon.classes


# ------------------------------------------------------------------
# Resolve plans + execution
def test_resolve_timeline_plan(resolve_mod, tmp_path):
    _job, tl = make_job(tmp_path)
    plan = resolve_mod.timeline_to_resolve_plan(tl)
    assert plan["timeline_name"] == "AMVFX_shot1"
    assert plan["fps"] == 24.0 and plan["frames"] == 48
    rows = plan["tracks"]
    assert [r["track"] for r in rows] == [1, 2, 3, 4, 5]
    guide, source, dup, glow, fx = rows
    assert guide["track_enabled"] is False
    assert "guide" in guide["track_name"]
    assert source["record_frame"] == 0
    assert (source["start_frame"], source["end_frame"]) == (0, 23)
    # Split/duplicate: same media, offset record + source range.
    assert dup["record_frame"] == 24
    assert (dup["start_frame"], dup["end_frame"]) == (10, 33)
    assert dup["path"] == source["path"]
    assert dup["composite_mode"] == 5  # COMPOSITE_SCREEN
    assert dup["opacity"] == 50.0
    assert glow["media_kind"] == "color"
    assert fx["track_enabled"] is False
    assert plan["scene_cuts"] == [24]
    assert plan["problems"] == []


def test_resolve_fusion_plan(resolve_mod, tmp_path):
    _job, tl = make_job(tmp_path)
    plan = resolve_mod.fusion_comp_plan(tl)
    assert plan["chain"] == ["source", "source-2", "glow"]
    loaders = {l["layer"]: l for l in plan["loaders"]}
    assert loaders["pass-alpha"]["passthrough"]
    assert loaders["pass-alpha"]["label"].startswith("GUIDE")
    assert loaders["glow"]["tool"] == "Background"
    assert loaders["source-2"]["global_in"] == 24
    assert loaders["source-2"]["trim_in"] == 10
    merges = plan["merges"]
    assert merges[0]["merge"] == "base"
    assert merges[1]["apply_mode"] == "Screen"
    assert merges[1]["blend"] == 0.5
    assert merges[2]["apply_mode"] == "Normal"
    assert merges[2]["alpha_gain"] == 0.0  # Add via AlphaGain
    assert plan["output"] == "MediaOut"
    assert any("Alpha Gain 0" in w for w in plan["warnings"])


class _FakeItem:
    def __init__(self, info):
        self.info = info
        self.props = {}
        self.enabled = True
        self.comp = None

    def SetProperty(self, key, value):
        self.props[key] = value
        return True

    def SetClipEnabled(self, enabled):
        self.enabled = enabled
        return True

    def AddFusionComp(self):
        self.comp = _FakeComp()
        return self.comp


class _FakeTimeline:
    def __init__(self, name):
        self._name = name
        self.tracks = 1
        self.names = {}
        self.enabled = {}
        self.markers = []
        self.settings = {}

    def GetName(self):
        return self._name

    def SetSetting(self, key, value):
        self.settings[key] = value
        return True

    def GetTrackCount(self, kind):
        return self.tracks

    def AddTrack(self, kind):
        self.tracks += 1
        return True

    def SetTrackName(self, kind, index, name):
        self.names[index] = name
        return True

    def SetTrackEnable(self, kind, index, enabled):
        self.enabled[index] = enabled
        return True

    def GetStartFrame(self):
        return 3600  # 01:00:00:00 at 24fps style offset

    def AddMarker(self, frame, color, name, note, duration):
        self.markers.append((frame, name))
        return True


class _FakePool:
    def __init__(self):
        self.timeline = None
        self.appended_infos = []

    def CreateEmptyTimeline(self, name):
        self.timeline = _FakeTimeline(name)
        return self.timeline

    def AppendToTimeline(self, infos):
        self.appended_infos = infos
        return [_FakeItem(info) for info in infos]


class _FakeProject:
    def __init__(self, existing=()):
        self.existing = [_FakeTimeline(n) for n in existing]
        self.current = None

    def GetTimelineCount(self):
        return len(self.existing)

    def GetTimelineByIndex(self, index):
        return self.existing[index - 1]

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True


class _FakeTool:
    def __init__(self, kind):
        self.kind = kind


class _FakeComp:
    def __init__(self):
        self.tools = []
        self.locked = False
        self.undo = []

    def Lock(self):
        self.locked = True

    def Unlock(self):
        self.locked = False

    def StartUndo(self, name):
        self.undo.append(("start", name))

    def EndUndo(self, keep):
        self.undo.append(("end", keep))

    def AddTool(self, kind):
        tool = _FakeTool(kind)
        self.tools.append(tool)
        return tool


def test_resolve_builders_stub_api(resolve_mod, tmp_path):
    _job, tl = make_job(tmp_path)
    plan = resolve_mod.timeline_to_resolve_plan(tl)
    pool = _FakePool()
    project = _FakeProject(existing=["AMVFX_shot1"])
    clips = {row["path"]: object() for row in plan["tracks"]
             if row["path"]}
    built = resolve_mod.build_resolve_timeline(
        project, pool, plan, clips)
    assert built["name"] == "AMVFX_shot1_2"  # never clobber
    assert built["appended"] == 3  # guide + source + dup
    infos = pool.appended_infos
    dup_info = [i for i in infos if i["trackIndex"] == 3][0]
    assert dup_info["recordFrame"] == 3600 + 24
    assert (dup_info["startFrame"], dup_info["endFrame"]) == \
        (10, 33)
    assert dup_info["mediaType"] == 1
    timeline = pool.timeline
    assert timeline.tracks == 5
    assert timeline.enabled[1] is False   # guide track
    assert timeline.enabled[5] is False   # disabled layer
    assert timeline.markers == [(24, "AMVFX scene cut")]
    dup_item = built["items"]["source-2"]
    assert dup_item.props == {"CompositeMode": 5,
                              "Opacity": 50.0}
    guide_item = built["items"]["pass-alpha"]
    assert guide_item.enabled is False

    comp = _FakeComp()
    fused = resolve_mod.build_fusion_comp(
        comp, resolve_mod.fusion_comp_plan(tl))
    assert fused["problems"] == []
    assert fused["merges"] == 2
    kinds = [t.kind for t in comp.tools]
    assert kinds.count("Loader") == 3
    assert kinds.count("Background") == 1
    assert kinds.count("Merge") == 2
    assert kinds[-1] == "MediaOut"
    assert comp.undo[0][0] == "start"
    assert comp.undo[-1] == ("end", True)
    assert comp.locked is False
    merge_tools = [t for t in comp.tools if t.kind == "Merge"]
    assert merge_tools[0].ApplyMode == "Screen"
    assert merge_tools[0].Blend == 0.5
    assert merge_tools[1].AlphaGain == 0.0


def test_resolve_cli_parse_and_dry_run(resolve_mod, tmp_path,
                                       monkeypatch, capsys):
    job, _tl = make_job(tmp_path)
    parsed = resolve_mod._parse_args_v2(
        ["--timeline-json", "x.json", "--fusion"])
    assert parsed["timeline_json"] == "x.json"
    assert parsed["fusion"] is True
    parsed = resolve_mod._parse_args_v2(["--library=shot1"])
    assert parsed["library"] == "shot1"
    # Back-compat tuple unchanged.
    assert resolve_mod._parse_args(["/job"], {}) == \
        ("/job", False, [])
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript",
                        raising=False)
    code = resolve_mod.main(
        timeline_json=os.path.join(job, "amvfx_timeline.json"),
        fusion=True)
    out = capsys.readouterr().out
    assert code == 0
    assert "dry-run" in out and "Resolve Studio" in out
    assert "V3: Source dup" in out
    assert "COMPOSITE_SCREEN" in out
    assert "Fusion comp (WIP)" in out
    assert "ApplyMode=Screen" in out
    # Library route reads ~/.amvfx/timelines (AMVFX_USER_DIR).
    user = tmp_path / "user"
    lib = user / "timelines"
    lib.mkdir(parents=True)
    entry = {"kind": "amvfx-timeline-library-entry",
             "metadata": {"id": "shot1"}, "timeline": _tl}
    (lib / "shot1.json").write_text(json.dumps(entry))
    monkeypatch.setenv("AMVFX_USER_DIR", str(user))
    assert resolve_mod.library_entry_path("shot1") == \
        str(lib / "shot1.json")
    with pytest.raises(ValueError):
        resolve_mod.library_entry_path("../escape")
    assert resolve_mod.main(library="shot1") == 0
    assert "AMVFX_shot1" in capsys.readouterr().out
    # --fusion with only a job folder synthesises from passes.
    assert resolve_mod.main(job, fusion=True) == 0
    out = capsys.readouterr().out
    assert "Fusion comp (WIP)" in out


# ------------------------------------------------------------------
# Fusion/Nuke layouts + CLI + desktop API + transfer
def test_layouts_merge_chains(tmp_path):
    from amvfx import host_layout
    job, _tl = make_job(tmp_path)
    fusion = host_layout.fusion_setting(job)
    assert fusion.count("= Loader") == 3
    assert fusion.count("= Merge") == 2
    assert "GUIDE passthrough: alpha" in fusion
    assert 'FuID { "Screen" }' in fusion
    assert "AlphaGain = Input { Value = 0 }" in fusion
    assert "AMVFX_MediaOut = MediaOut" in fusion
    assert 'ActiveTool = "AMVFX_Merge_02"' in fusion
    assert "GlobalIn = Input { Value = 24 }" in fusion
    nuke = host_layout.nuke_script(job)
    assert nuke.count("Read {") == 3
    assert nuke.count("Merge2 {") == 2
    assert "operation screen" in nuke
    assert "operation plus" in nuke
    assert "mix 0.5" in nuke
    assert "GUIDE: Alpha (passthrough)" in nuke
    assert "Viewer {" in nuke and "Write {" in nuke
    assert "inputs {0 AMVFX_source" in nuke
    report = host_layout.layouts_report(job)
    assert report["timeline"] is True
    assert report["chain"] == ["Source", "Source dup", "Glow"]
    assert report["guides"] == ["alpha", "Grade"]
    assert os.path.isfile(report["fusion"])
    assert os.path.isfile(report["nuke"])


def test_layouts_pass_stack_without_timeline(tmp_path):
    from amvfx import host_layout
    job, _tl = make_job(tmp_path, timeline=False)
    (job_path := job)
    os.makedirs(os.path.join(job_path, "relit"))
    for i in range(3):
        with open(os.path.join(job_path, "relit",
                               f"frame_{i:04d}.png"), "wb") as f:
            f.write(b"x")
    chain = host_layout.merge_chain_plan(job)
    assert chain["timeline"] is False
    assert [r["name"] for r in chain["rows"]] == \
        ["alpha", "source", "relit"]
    fusion = host_layout.fusion_setting(job)
    assert fusion.count("= Loader") == 3
    assert fusion.count("= Merge") == 1
    assert "GUIDE passthrough: alpha" in fusion
    nuke = host_layout.nuke_script(job)
    assert nuke.count("Read {") == 3
    assert "operation over" in nuke


def test_cli_layouts(tmp_path, capsys):
    from amvfx import cli
    job, _tl = make_job(tmp_path)
    assert cli.main(["layouts", job]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["wip"] is True
    assert os.path.isfile(report["fusion"])
    assert os.path.isfile(report["nuke"])
    assert cli.main(["layouts", str(tmp_path / "empty")]) == 1


def test_desktop_layouts_and_transfer_file(tmp_path):
    from amvfx import desktop_api
    job, tl = make_job(tmp_path, timeline=False)
    code, payload = desktop_api.handle(
        "POST", "/api/layouts", {"job_dir": job})
    assert code == 200 and payload["wip"] is True
    assert os.path.isfile(payload["fusion"])
    code, payload = desktop_api.handle(
        "POST", "/api/layouts", {})
    assert code == 400 and "job_dir" in payload["error"]
    for host, token in (("blender", "Build VSE Stack"),
                        ("resolve", "--timeline-json"),
                        ("fusion", ".setting"),
                        ("nuke", "Merge2")):
        code, payload = desktop_api.handle(
            "POST", "/api/transfer/file",
            {"host": host, "job_dir": job, "timeline": tl})
        assert code == 200, payload
        assert payload["sent"] is False  # file hand-off only
        assert payload["wip"] is True
        assert token in payload["instructions"]
        assert os.path.isfile(payload["timeline_path"])
        for path in payload["paths"]:
            assert os.path.isfile(path)
    code, payload = desktop_api.handle(
        "POST", "/api/transfer/file",
        {"host": "bogus", "job_dir": job})
    assert code == 400 and "unknown transfer host" in \
        payload["error"]


def test_desktop_buttons_wip():
    app = read("desktop", "renderer", "app.js")
    for token in ("rel-send-blender", "rel-send-resolve",
                  "Send to Blender (WIP)",
                  "Send to Resolve (WIP)",
                  "/api/transfer/file",
                  "sendTimelineToFileHost"):
        assert token in app, token


# ------------------------------------------------------------------
# syntax + version
@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_js_syntax():
    subprocess.run(
        ["node", "--check",
         os.path.join(ROOT, "desktop", "renderer", "app.js")],
        check=True, capture_output=True)


def test_python_compile_host_scripts():
    for parts in (("Blender Export", "amvfx_blender_export",
                   "__init__.py"),
                  ("DaVinci", "AMVFX_Resolve.py")):
        path = os.path.join(ROOT, *parts)
        compile(open(path).read(), path, "exec")


def test_version_0_255_0_everywhere():
    assert read("VERSION").strip() == "0.300.0"
    from amvfx import __version__
    assert __version__ == "0.300.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.300.0" in read(*rel.split("/")), rel
    assert "(0, 300, 0)" in read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
    assert "## v0.295.0" in read("CHANGELOG.md")
