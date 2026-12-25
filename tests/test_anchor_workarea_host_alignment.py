"""Anchor bundle v0.289.0: work-area relit alignment in hosts.

Bundle 24 (v0.282.0) renders a work area keeping original frame
numbers (sequence) / trimming the movie, recording frame_range
{start, end} 0-based inclusive in relight_settings.json -- but no
host read it, so a work-area relit landed at time 0 against the
wrong source frames, and the AE ScriptUI relit import never
conformed sequence fps (AE assumes the Sequence Footage
preference rate, default 30). This bundle aligns every host:
AE ScriptUI + CEP (conform + startTime offset), Resolve
(record_frame offset), Blender add-on (ImageUser frame_start /
actual duration), Fusion pass stack (Global/Trim on first > 0),
and the standalone Blender plate loader (animated sequences).

Real AE/Blender/Resolve/Fusion execution still needs John's
machine; bpy is stubbed and the JSX is source-pinned.
"""
import importlib.util
import json
import os
import sys
import types
from collections import defaultdict

import pytest

from amvfx import host_layout
from amvfx import __version__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def _write(job, rel, data=b"x"):
    path = os.path.join(job, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def _job(tmp_path, frame_range="default", relit_frames=range(48, 60),
         source_frames=range(60)):
    job = str(tmp_path)
    for i in source_frames:
        _write(job, f"source/frame_{i:04d}.png")
    for i in relit_frames:
        _write(job, f"relit/frame_{i:04d}.png")
    with open(os.path.join(job, "manifest.json"), "w") as f:
        json.dump({"frames": 60, "passes": ["source"], "fps": 24,
                   "exports": {"output_mode": "sequence",
                               "image_format": "png", "fps": 24}}, f)
    record = {"output_mode": "sequence", "image_format": "png",
              "fps": 24, "frames": len(list(relit_frames))}
    if frame_range == "default":
        record["frame_range"] = {"start": 48, "end": 59}
    elif frame_range is not None:
        record["frame_range"] = frame_range
    with open(os.path.join(job, "relight_settings.json"), "w") as f:
        json.dump(record, f)
    return job


# ---- Resolve ------------------------------------------------------

def _load_resolve():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_workarea",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


resolve_mod = _load_resolve()


def test_resolve_workarea_relit_record_frame(tmp_path):
    job = _job(tmp_path)
    plan = resolve_mod.job_import_plan(job)
    assert plan["relit_start_frame"] == 48
    # Item tuples keep their 4-shape for existing consumers.
    assert all(len(item) == 4 for item in plan["items"])
    stack = resolve_mod.timeline_stack_plan(job, plan)
    by_name = {t["name"]: t for t in stack["tracks"]}
    assert by_name["relit"]["record_frame"] == 48
    assert by_name["relit"]["frames"] == 12
    assert by_name["source"]["record_frame"] == 0
    # Duration accounts offset + frames (48 + 12 = the 60 job).
    assert stack["duration_frames"] == 60
    # Synthesised Fusion timeline: relit layer starts at 48.
    tl, problems = resolve_mod._synth_timeline_from_job(job)
    relit = [l for l in tl["layers"] if l["name"] == "relit"][0]
    assert relit["start_frame"] == 48
    assert relit["in_frame"] == 0
    assert relit["duration_frames"] == 12
    assert tl["frames"] == 60


def test_resolve_whole_job_and_missing_key(tmp_path):
    job = _job(tmp_path, frame_range=None,
               relit_frames=range(60))
    plan = resolve_mod.job_import_plan(job)
    assert plan["relit_start_frame"] == 0
    stack = resolve_mod.timeline_stack_plan(job, plan)
    assert all(t["record_frame"] == 0 for t in stack["tracks"])
    assert stack["duration_frames"] == 60
    # A hand-built plan without the key means offset 0.
    bare = {"items": [("relit", "/j/relit/frame_0048.png",
                       "sequence", 12)],
            "problems": [], "fps": 24}
    stack = resolve_mod.timeline_stack_plan("/j", bare)
    assert stack["tracks"][0]["record_frame"] == 0
    assert stack["duration_frames"] == 12


@pytest.mark.parametrize("bad", [
    {"start": True, "end": 59},
    {"start": -1, "end": 59},
    {"start": "48", "end": 59},
    {"start": 48.5, "end": 59},
    {"start": 48, "end": 10},
    {"end": 59},
    "48-59",
    48,
])
def test_resolve_invalid_frame_range_named_and_ignored(tmp_path, bad):
    job = _job(tmp_path, frame_range=bad)
    plan = resolve_mod.job_import_plan(job)
    assert plan["relit_start_frame"] == 0
    assert any("frame_range" in p and "invalid" in p
               for p in plan["problems"])
    stack = resolve_mod.timeline_stack_plan(job, plan)
    by_name = {t["name"]: t for t in stack["tracks"]}
    assert by_name["relit"]["record_frame"] == 0


# ---- Fusion / Nuke pass stack -------------------------------------

def test_fusion_pass_stack_workarea_global_trim(tmp_path):
    job = _job(tmp_path)
    chain = host_layout.merge_chain_plan(job)
    rows = {r["name"]: r for r in chain["rows"]}
    assert rows["relit"]["first"] == 48
    assert rows["relit"]["last"] == 59
    assert rows["relit"]["start_frame"] == 48
    assert rows["source"]["start_frame"] == 0
    fusion = host_layout.fusion_setting(job)
    # Only the work-area relit Loader carries Global/Trim, at its
    # original frame numbers; whole-job source emits none.
    assert fusion.count("GlobalIn") == 1
    assert "GlobalIn = Input { Value = 48 }" in fusion
    assert "GlobalOut = Input { Value = 59 }" in fusion
    assert "TrimIn = Input { Value = 48 }" in fusion
    assert "TrimOut = Input { Value = 59 }" in fusion
    # Nuke Read already used absolute first/last.
    nuke = host_layout.nuke_script(job)
    assert " first 48" in nuke and " last 59" in nuke


def test_fusion_pass_stack_whole_job_no_global(tmp_path):
    job = _job(tmp_path, frame_range=None, relit_frames=range(60))
    fusion = host_layout.fusion_setting(job)
    assert "GlobalIn" not in fusion
    assert "TrimIn" not in fusion


# ---- Blender add-on ------------------------------------------------

class _Sock:
    default_value = None


class _SockDict(defaultdict):
    def __init__(self):
        super().__init__(_Sock)

    def get(self, key, default=None):
        return self[key] if key in self else default


class _Node:
    def __init__(self, kind):
        self.type = kind
        self.name = kind
        self.label = ""
        self.location = (0, 0)
        self.inputs = _SockDict()
        self.outputs = _SockDict()
        self.image = None
        self.image_user = types.SimpleNamespace(
            frame_duration=1, use_auto_refresh=False)


class _Nodes:
    def __init__(self):
        self.items = []

    def new(self, kind):
        node = _Node(kind)
        self.items.append(node)
        return node

    def clear(self):
        self.items = []


class _NodeGroup:
    def __init__(self, name):
        self.name = name
        self.nodes = _Nodes()
        self.links = types.SimpleNamespace(new=lambda a, b: None)
        self.interface = types.SimpleNamespace(
            new_socket=lambda **kw: _Sock())


class _Img:
    def __init__(self, path):
        self.filepath = path
        self.source = "FILE"
        self.size = (64, 36)
        self.name = os.path.basename(path)
        self.frame_duration = 1
        self.colorspace_settings = types.SimpleNamespace(name="")


def _load_addon():
    bpy = types.ModuleType("bpy")
    props = types.ModuleType("bpy.props")
    for name in ("BoolProperty", "EnumProperty", "FloatProperty",
                 "IntProperty", "StringProperty", "PointerProperty",
                 "CollectionProperty"):
        setattr(props, name, lambda **kw: None)
    btypes = types.ModuleType("bpy.types")
    for name in ("Operator", "Panel", "PropertyGroup"):
        setattr(btypes, name, type(name, (), {}))
    bpy.props, bpy.types = props, btypes
    bpy.app = types.SimpleNamespace(handlers=types.SimpleNamespace(
        persistent=lambda f: f, frame_change_post=[]))
    bpy.utils = types.SimpleNamespace(
        register_class=lambda c: None, unregister_class=lambda c: None)
    bpy.path = types.SimpleNamespace(abspath=lambda p: p)
    groups = {}
    bpy.data = types.SimpleNamespace(
        images=types.SimpleNamespace(load=_Img),
        node_groups=types.SimpleNamespace(
            get=groups.get,
            new=lambda name, kind: groups.setdefault(
                name, _NodeGroup(name)),
            remove=lambda ng: groups.pop(ng.name, None)))
    saved = {k: sys.modules.get(k)
             for k in ("bpy", "bpy.props", "bpy.types")}
    sys.modules.update({"bpy": bpy, "bpy.props": props,
                        "bpy.types": btypes})
    sys.path.insert(0, os.path.join(ROOT, "Blender Export"))
    try:
        sys.modules.pop("amvfx_blender_export", None)
        import amvfx_blender_export as addon
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    return addon


addon = _load_addon()


def test_blender_relit_timing_workarea(tmp_path):
    job = _job(tmp_path)
    # Scene frame 49 shows relit file 48, aligned with source.
    assert addon._relit_timing(job, 60) == (49, 12)
    user = types.SimpleNamespace()
    img = types.SimpleNamespace(
        filepath=os.path.join(job, "relit", "frame_0048.png"),
        source="SEQUENCE")
    addon._apply_image_user(user, img, 12, start_frame=49)
    assert (user.frame_duration, user.frame_start,
            user.frame_offset, user.use_auto_refresh) == \
        (12, 49, 47, True)
    # Default start stays 1 for whole-job passes / other callers.
    user2 = types.SimpleNamespace()
    addon._apply_image_user(
        user2, types.SimpleNamespace(
            filepath="/j/source/frame_0000.png", source="SEQUENCE"),
        60)
    assert (user2.frame_duration, user2.frame_start,
            user2.frame_offset) == (60, 1, -1)


def test_blender_relit_timing_fallbacks(tmp_path):
    # No record frames: files on disk count.
    job = _job(tmp_path / "a")
    record_path = os.path.join(job, "relight_settings.json")
    record = json.load(open(record_path))
    del record["frames"]
    json.dump(record, open(record_path, "w"))
    assert addon._relit_timing(job, 60) == (49, 12)
    # Invalid frame_range: whole job, actual relit count.
    job = _job(tmp_path / "b", frame_range={"start": True})
    assert addon._relit_timing(job, 60) == (1, 12)
    # Trimmed movie: record frames + start, no sequence files.
    job = str(tmp_path / "c")
    os.makedirs(job)
    _write(job, "relit.mp4")
    json.dump({"output_mode": "video", "video_container": "mp4",
               "fps": 24, "frames": 12,
               "frame_range": {"start": 48, "end": 59}},
              open(os.path.join(job, "relight_settings.json"), "w"))
    assert addon._relit_timing(job, 60) == (49, 12)


def test_blender_build_group_relit_offset(tmp_path):
    job = _job(tmp_path)
    props = types.SimpleNamespace(
        prefer_mp4=True, z_depth_strength=0.35,
        z_depth_midlevel=0.5, normal_strength=1.0)
    ng, loaded = addon.build_group(job, 60, props,
                                   addon._job_manifest(job))
    assert "relit" in loaded and "source" in loaded
    nodes = {n.name: n for n in ng.nodes.items}
    relit_user = nodes["AMVFX_relit"].image_user
    assert (relit_user.frame_start, relit_user.frame_duration,
            relit_user.frame_offset) == (49, 12, 47)
    source_user = nodes["AMVFX_source"].image_user
    assert (source_user.frame_start, source_user.frame_duration,
            source_user.frame_offset) == (1, 60, -1)


# ---- Standalone Blender plate loader -------------------------------

def _load_loader():
    bpy = types.ModuleType("bpy")
    saved = sys.modules.get("bpy")
    sys.modules["bpy"] = bpy
    try:
        spec = importlib.util.spec_from_file_location(
            "amvfx_loader_workarea",
            os.path.join(ROOT, "blender", "amvfx_loader.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if saved is None:
            sys.modules.pop("bpy", None)
        else:
            sys.modules["bpy"] = saved
    return module


loader = _load_loader()


def test_loader_sequence_files_formats_and_sort(tmp_path):
    job = str(tmp_path)
    for i in (2, 10, 1):
        _write(job, f"basecolor/frame_{i:04d}.jpg")
    _write(job, "basecolor/frame_0000.png")  # minority format
    _write(job, "basecolor/contact_sheet.jpg")  # not a frame
    files = loader._sequence_files(job, "basecolor")
    assert [os.path.basename(f) for f in files] == [
        "frame_0001.jpg", "frame_0002.jpg", "frame_0010.jpg"]
    assert loader._first_number(files[0]) == 1
    assert loader._first_number("frame_0048.png") == 48
    assert loader._first_number("still.png") is None
    assert loader._sequence_files(job, "missing") == []
    # Single still: one file, no sequence.
    _write(job, "alpha/still.tif")
    assert len(loader._sequence_files(job, "alpha")) == 1


def test_loader_build_material_animates(tmp_path):
    job = str(tmp_path)
    for i in range(3):
        _write(job, f"basecolor/frame_{i:04d}.png")
        _write(job, f"roughness/frame_{i:04d}.png")
    _write(job, "alpha/still.png")

    class Img:
        def __init__(self, path):
            self.filepath = path
            self.source = "FILE"
            self.colorspace_settings = types.SimpleNamespace(name="")

    class Node:
        def __init__(self, kind):
            self.kind = kind
            self.image = None
            self.image_user = types.SimpleNamespace()
            self.inputs = _SockDict()
            self.outputs = _SockDict()

    nodes = []

    class Nodes:
        def __getitem__(self, name):
            node = Node(name)
            nodes.append(node)
            return node

        def new(self, kind):
            node = Node(kind)
            nodes.append(node)
            return node

    mat = types.SimpleNamespace(
        use_nodes=False,
        node_tree=types.SimpleNamespace(
            nodes=Nodes(),
            links=types.SimpleNamespace(new=lambda a, b: None)))
    loader.bpy.data = types.SimpleNamespace(
        materials=types.SimpleNamespace(new=lambda name: mat),
        images=types.SimpleNamespace(load=Img))
    assert loader.build_material(job) is mat
    tex = [n for n in nodes if n.kind == "ShaderNodeTexImage"]
    assert len(tex) == 3  # basecolor, roughness, alpha still
    animated = [n for n in tex if n.image.source == "SEQUENCE"]
    assert len(animated) == 2
    for node in animated:
        user = node.image_user
        assert (user.frame_duration, user.frame_start,
                user.frame_offset, user.use_auto_refresh) == \
            (3, 1, -1, True)
    still = [n for n in tex if n.image.source == "FILE"]
    assert len(still) == 1
    assert not hasattr(still[0].image_user, "frame_duration")


# ---- AE ScriptUI + CEP source pins ---------------------------------

def _relit_import_block(text, start_marker, end_marker):
    start = text.index(start_marker)
    end = text.index(end_marker, start)
    return text[start:end]


def test_ae_scriptui_relit_conform_and_workarea():
    panel = _read("AE", "AMVFX_Panel.jsx")
    block = _relit_import_block(
        panel, 'app.beginUndoGroup("AMVFX: import relit")',
        "var btnReadLights")
    # Sequence fps conformed from record fps else manifest fps,
    # only for a real sequence (conform errors on stills).
    assert "amvfxSaneFps(record && record.fps)" in block
    assert "amvfxManifestFps(amvfxReadManifest(out.fsName))" in block
    assert "files.length > 1 && relitFps > 0" in block
    assert "item.mainSource.conformFrameRate = relitFps" in block
    # Work-area offset on top of the source in-point, named.
    assert "record.frame_range" in block
    assert "layer.startTime = baseIn + waStart / relitFps" in block
    assert "work-area offset +" in block
    assert "waNote" in block


def test_cep_relit_workarea_offset():
    host = _read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
    block = _relit_import_block(
        host, "function amvfxImportRelitJson",
        "function amvfxImportStagedJson")
    assert "record.frame_range" in block
    assert "amvfxSaneFps(record && record.fps)" in block
    assert "layer.startTime = baseIn + waStart / relitFps" in block
    assert "work-area offset " in block
    # Existing source-in-point alignment kept as the base.
    assert "layer.startTime = baseIn" in block


def test_version_0_284_0():
    assert _read("VERSION").strip() == "0.308.0"
    assert __version__ == "0.308.0"
    assert '"version": "0.308.0"' in _read("desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert addon.bl_info["version"] == (0, 308, 0)
    assert resolve_mod.__version__ == "0.308.0"
