"""v0.238.0: Blender one-step Build Everything + Resolve stack (#20).

Blender: panel Job Status header (job, present/missing passes,
fps), Build Everything operator (plate+camera+ground+rig+lamps+
compositor as applicable, EXR-only -> compositor alone, nothing
loadable -> nothing built), validation before destructive rebuild
(build_group loads passes before removing the old AMVFX_PBR
group), and the operator try/report wrapper. Helpers are bpy-free;
bpy is stubbed just enough to import the add-on — real Blender
execution still needs John's machine.

Resolve: opt-in timeline stack behind --timeline /
AMVFX_RESOLVE_TIMELINE / build_timeline=True (default bin import
unchanged), pure timeline_stack_plan dry-run (source on top,
aligned at start), and build_timeline_stack against a stubbed
Resolve API (new timeline only, unique name, whole video-only
clips, missing pass named with its track left empty).
"""
import importlib.util
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return f.read()


# ------------------------------------------------------------------
# Blender add-on under a stub bpy
# ------------------------------------------------------------------

class _Sock:
    def __init__(self, name):
        self.name = name
        self.default_value = None


class _SockColl:
    def __init__(self):
        self._d = {}

    def __getitem__(self, name):
        return self._d.setdefault(name, _Sock(name))

    def get(self, name, default=None):
        return self._d.get(name, default)

    def __contains__(self, name):
        return name in self._d

    def __iter__(self):
        return iter(self._d.values())


class _Node:
    def __init__(self, kind):
        self.type = kind
        self.name = kind
        self.label = ""
        self.location = (0, 0)
        self.inputs = _SockColl()
        self.outputs = _SockColl()
        self.image = None
        self.image_user = types.SimpleNamespace(
            frame_duration=1, use_auto_refresh=False)
        if kind == "CompositorNodeImage":
            self.outputs["Image"]
        if kind in ("CompositorNodeViewer",
                    "CompositorNodeComposite"):
            self.inputs["Image"]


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
        return iter(list(self.items))


class _Links:
    def __init__(self):
        self.items = []

    def new(self, a, b):
        self.items.append((a, b))


class _NodeGroup:
    def __init__(self, name):
        self.name = name
        self.nodes = _Nodes()
        self.links = _Links()
        self.interface = types.SimpleNamespace(
            new_socket=lambda **kw: _Sock(kw["name"]))


class _Img:
    def __init__(self, path):
        self.filepath = path
        self.source = "FILE"
        self.size = (64, 36)
        self.name = os.path.basename(path)
        self.colorspace_settings = types.SimpleNamespace(name="")


def _load_addon():
    bpy = types.ModuleType("bpy")
    props = types.ModuleType("bpy.props")
    for name in ("BoolProperty", "EnumProperty", "FloatProperty",
                 "IntProperty", "StringProperty", "PointerProperty"):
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
    groups = []

    def _get(name):
        return next((g for g in groups if g.name == name), None)

    def _new(name, kind):
        group = _NodeGroup(name)
        groups.append(group)
        return group

    bpy.data = types.SimpleNamespace(
        images=types.SimpleNamespace(load=_Img),
        node_groups=types.SimpleNamespace(
            get=_get, new=_new,
            remove=lambda ng: groups.remove(ng)))
    bpy._groups = groups
    saved = {k: sys.modules.get(k)
             for k in ("bpy", "bpy.props", "bpy.types")}
    sys.modules.update({"bpy": bpy, "bpy.props": props,
                        "bpy.types": btypes})
    try:
        spec = importlib.util.spec_from_file_location(
            "amvfx_blender_onestep237",
            os.path.join(ROOT, "Blender Export",
                         "amvfx_blender_export", "__init__.py"))
        addon = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(addon)
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    addon._stub_bpy = bpy
    return addon


addon = _load_addon()


def make_job(tmp_path, files, manifest=None, relight=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    for rel in files:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    if manifest is not None:
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    if relight is not None:
        (tmp_path / "relight_settings.json").write_text(
            json.dumps(relight))
    return str(tmp_path)


SEQ_MANIFEST = {"frames": 3,
                "passes": ["source", "alpha", "depth"],
                "exports": {"output_mode": "sequence",
                            "image_format": "png", "fps": 23.976}}


def seq_job(tmp_path, present=("source", "depth")):
    files = [f"{name}/frame_{i:04d}.png"
             for name in present for i in range(3)]
    return make_job(tmp_path, files, SEQ_MANIFEST)


def _props(**kw):
    base = dict(prefer_mp4=True, z_depth_strength=0.35,
                z_depth_midlevel=0.5, normal_strength=1.0,
                job_dir="")
    base.update(kw)
    return types.SimpleNamespace(**base)


def _context(job):
    return types.SimpleNamespace(
        scene=types.SimpleNamespace(amvfx=_props(job_dir=job)))


# --- status header + plan (bpy-free) ---

def test_job_status_and_header_lines(tmp_path):
    job = seq_job(tmp_path / "shot1")
    status = addon._job_status(job)
    assert status["exists"] and status["name"] == "shot1"
    assert status["present"] == ["source", "depth"]
    assert status["missing"] == ["alpha"]
    assert status["fps"] == 23.976 and status["frames"] == 3
    assert status["has_exr"] is False and status["exr_only"] is False
    lines = addon._status_header_lines(status)
    assert lines[0] == "Job: shot1"
    assert "source, depth" in lines[1]
    assert lines[2] == "Missing: alpha"
    assert "23.976 fps" in lines[3] and "3 frame(s)" in lines[3]


def test_job_status_no_job_and_missing_folder(tmp_path):
    assert addon._status_header_lines(addon._job_status(""))[0] == \
        "Job: none picked yet"
    status = addon._job_status(str(tmp_path / "nope"))
    assert status["exists"] is False
    assert "not found" in addon._status_header_lines(status)[0]
    assert addon._build_everything_plan(status) == []
    assert addon._build_everything_plan(addon._job_status("")) == []


def test_build_everything_plan_applicable_steps(tmp_path):
    job = seq_job(tmp_path / "a")
    assert addon._build_everything_plan(addon._job_status(job)) == [
        "plate", "camera", "ground", "key_light", "fill_light",
        "rim_light", "background_light", "second_background_light",
        "practical_lamp", "practical2_lamp"]
    # EXR companion adds the compositor step last.
    job = make_job(tmp_path / "b",
                   ["source/frame_0000.png", "exr/frame_0000.exr"],
                   {"frames": 1, "passes": ["source"],
                    "exports": {"output_mode": "sequence",
                                "image_format": "png",
                                "multilayer_exr": True}})
    plan = addon._build_everything_plan(addon._job_status(job))
    assert plan[-1] == "compositor" and plan[0] == "plate"
    # EXR-only: compositor alone, header says so.
    job = make_job(tmp_path / "c", ["exr/frame_0000.exr"],
                   {"frames": 1, "passes": ["source", "depth"],
                    "exports": {"output_mode": "exr"}})
    status = addon._job_status(job)
    assert status["exr_only"] is True
    assert status["present"] == ["source", "depth"]
    assert addon._build_everything_plan(status) == ["compositor"]
    assert any("EXR-only" in line
               for line in addon._status_header_lines(status))
    # Nothing loadable and no EXR: plans nothing.
    job = make_job(tmp_path / "d", [], SEQ_MANIFEST)
    assert addon._build_everything_plan(addon._job_status(job)) == []
    # No plate-image pass: camera step drops out, rig stays.
    job = make_job(tmp_path / "e", ["alpha/frame_0000.png"],
                   {"frames": 1, "passes": ["alpha"],
                    "exports": {"output_mode": "sequence",
                                "image_format": "png"}})
    plan = addon._build_everything_plan(addon._job_status(job))
    assert "camera" not in plan and plan[0] == "plate"
    assert "key_light" in plan


# --- build_group: validate before destructive rebuild ---

def test_build_group_keeps_old_group_when_nothing_loads(tmp_path):
    addon._stub_bpy._groups.clear()
    job = seq_job(tmp_path / "good")
    ng, loaded = addon.build_group(job, 3, _props())
    assert loaded == ["source", "depth"]
    assert addon._stub_bpy.data.node_groups.get("AMVFX_PBR") is ng
    # A job whose declared passes are all missing must not delete
    # the previous group.
    bad = make_job(tmp_path / "bad", [], SEQ_MANIFEST)
    ng2, loaded2 = addon.build_group(bad, 3, _props())
    assert loaded2 == [] and ng2 is ng
    assert addon._stub_bpy.data.node_groups.get("AMVFX_PBR") is ng
    # A successful rebuild replaces it (exactly one group).
    ng3, loaded3 = addon.build_group(job, 3, _props())
    assert loaded3 == ["source", "depth"] and ng3 is not ng
    assert [g.name for g in addon._stub_bpy._groups] == ["AMVFX_PBR"]


def test_build_group_load_failure_keeps_old_group(tmp_path,
                                                  monkeypatch):
    addon._stub_bpy._groups.clear()
    job = seq_job(tmp_path / "good")
    ng, _loaded = addon.build_group(job, 3, _props())

    def boom(*args, **kwargs):
        raise RuntimeError("corrupt frame")

    monkeypatch.setattr(addon, "_load_pass_image", boom)
    try:
        addon.build_group(job, 3, _props())
        raised = False
    except RuntimeError:
        raised = True
    assert raised
    assert addon._stub_bpy.data.node_groups.get("AMVFX_PBR") is ng


# --- operator wrapper + Build Everything orchestration ---

class _FakeOperator:
    bl_label = "Build Everything"

    def __init__(self):
        self.reports = []

    def report(self, level, msg):
        self.reports.append((level, msg))


def test_run_build_operator_wrapper():
    op = _FakeOperator()
    assert addon._run_build_operator(
        op, lambda ctx: (object(), "done"), None) == {"FINISHED"}
    assert op.reports[-1][0] == {"INFO"}
    assert addon._run_build_operator(
        op, lambda ctx: (None, "nope"), None) == {"CANCELLED"}
    assert op.reports[-1] == ({"ERROR"}, "nope")
    # Partial success keeps its WARNING level and finishes.
    assert addon._run_build_operator(
        op, lambda ctx: (object(), "half", "WARNING"),
        None) == {"FINISHED"}
    assert op.reports[-1][0] == {"WARNING"}

    def boom(ctx):
        raise ValueError("bad frame")

    assert addon._run_build_operator(op, boom, None) == {"CANCELLED"}
    level, msg = op.reports[-1]
    assert level == {"ERROR"}
    assert "Build Everything failed" in msg and "bad frame" in msg


def _stub_builders(monkeypatch, fail_at=None):
    calls = []
    names = {"plate": "build_plate", "camera": "build_camera",
             "ground": "build_ground_plane",
             "key_light": "build_key_light",
             "fill_light": "build_fill_light",
             "rim_light": "build_rim_light",
             "background_light": "build_background_light",
             "second_background_light":
                 "build_second_background_light",
             "practical_lamp": "build_practical_lamp",
             "practical2_lamp": "build_practical2_lamp",
             "compositor": "build_compositor"}
    for step, attr in names.items():
        def make(step=step):
            def builder(context):
                calls.append(step)
                if step == fail_at:
                    return None, f"{step} refused"
                return object(), f"{step} ok"
            return builder
        monkeypatch.setattr(addon, attr, make())
    return calls


def test_build_everything_runs_plan_in_order(tmp_path, monkeypatch):
    job = make_job(tmp_path / "shot",
                   ["source/frame_0000.png", "exr/frame_0000.exr"],
                   {"frames": 1, "passes": ["source"],
                    "exports": {"output_mode": "sequence",
                                "image_format": "png", "fps": 24,
                                "multilayer_exr": True}})
    calls = _stub_builders(monkeypatch)
    result, msg = addon.build_everything(_context(job))
    assert result is not None
    assert calls == list(addon.BUILD_EVERYTHING_STEPS)
    assert msg.startswith("Build Everything: plate, camera")


def test_build_everything_partial_is_warning(tmp_path, monkeypatch):
    job = seq_job(tmp_path / "shot")
    calls = _stub_builders(monkeypatch, fail_at="rim_light")
    outcome = addon.build_everything(_context(job))
    assert outcome[2] == "WARNING"
    assert "built plate, camera, ground plane, key light, " \
           "fill light" in outcome[1]
    assert "stopped at the rim light" in outcome[1]
    assert calls[-1] == "rim_light"  # later steps never ran


def test_build_everything_validation_builds_nothing(tmp_path,
                                                    monkeypatch):
    calls = _stub_builders(monkeypatch)
    empty = make_job(tmp_path / "empty", [], SEQ_MANIFEST)
    result, msg = addon.build_everything(_context(empty))
    assert result is None and "nothing to build" in msg
    assert "alpha" in msg  # missing declared passes named
    assert calls == []
    result, msg = addon.build_everything(_context(""))
    assert result is None and "Pick an AMVFX job folder" in msg
    assert calls == []


def test_build_everything_exr_only_compositor_alone(tmp_path,
                                                    monkeypatch):
    job = make_job(tmp_path / "exrjob", ["exr/frame_0000.exr"],
                   {"frames": 1, "passes": ["source"],
                    "exports": {"output_mode": "exr"}})
    calls = _stub_builders(monkeypatch)
    result, msg = addon.build_everything(_context(job))
    assert result is not None and calls == ["compositor"]


def test_blender_panel_and_operator_wiring_static():
    src = _read("Blender Export/amvfx_blender_export/__init__.py")
    assert 'bl_idname = "amvfx.build_everything"' in src
    assert 'bl_label = "Build Everything"' in src
    assert "AMVFX_OT_build_everything" in src.split("classes = (")[1]
    draw = src[src.index("class AMVFX_PT_panel"):]
    assert '"Job Status"' in draw
    assert "_status_header_lines" in draw
    assert '"amvfx.build_everything"' in draw
    # Header sits above the build buttons.
    assert draw.index('"Job Status"') < \
        draw.index('"amvfx.build_everything"') < \
        draw.index('"amvfx.build_plate"')
    # Every simple builder operator goes through the wrapper.
    assert src.count("_run_build_operator(self, build_") >= 20
    assert "result, msg = build_plate(context)" not in src


# ------------------------------------------------------------------
# Resolve timeline stack
# ------------------------------------------------------------------

def _load_resolve():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_onestep237",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


davinci = _load_resolve()


def resolve_seq_job(tmp_path):
    job = str(tmp_path / "shot1")
    for name in ("source", "alpha", "depth"):
        for i in range(4):
            path = f"{job}/{name}/frame_{i:04d}.png"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"x")
    with open(f"{job}/manifest.json", "w") as f:
        json.dump({"passes": ["source", "alpha", "depth"],
                   "exports": {"output_mode": "sequence",
                               "image_format": "png", "fps": 24}}, f)
    return job


def test_timeline_stack_plan_pure_source_on_top(tmp_path):
    job = resolve_seq_job(tmp_path)
    stack = davinci.timeline_stack_plan(job)
    assert stack["timeline_name"] == "AMVFX_shot1_passes"
    assert stack["fps"] == 24 and stack["duration_frames"] == 4
    assert stack["problems"] == []
    tracks = stack["tracks"]  # bottom-to-top
    assert [(t["track"], t["name"]) for t in tracks] == [
        (1, "depth"), (2, "alpha"), (3, "source")]
    assert tracks[-1]["name"] == "source"  # source on top
    assert all(t["record_frame"] == 0 for t in tracks)  # aligned
    assert all(t["frames"] == 4 and t["kind"] == "sequence"
               for t in tracks)


def test_timeline_stack_plan_movies_and_problems(tmp_path):
    job = str(tmp_path / "movie")
    os.makedirs(job)
    for name in ("source", "depth"):
        with open(f"{job}/{name}.mov", "wb") as f:
            f.write(b"x")
    with open(f"{job}/manifest.json", "w") as f:
        json.dump({"passes": ["source", "alpha", "depth"],
                   "exports": {"output_mode": "video",
                               "video_container": "mov"}}, f)
    stack = davinci.timeline_stack_plan(job)
    assert [t["name"] for t in stack["tracks"]] == ["depth", "source"]
    assert all(t["frames"] is None for t in stack["tracks"])
    assert stack["duration_frames"] is None
    assert any("alpha" in p for p in stack["problems"])


def test_parse_args_timeline_flag_and_env():
    assert davinci._parse_args(["/job"], {}) == ("/job", False, [])
    assert davinci._parse_args(["--timeline", "/job"], {}) == \
        ("/job", True, [])
    assert davinci._parse_args(["/job", "--stack-timeline"], {})[1]
    assert davinci._parse_args(
        [], {"AMVFX_RESOLVE_TIMELINE": "1"})[1] is True
    assert davinci._parse_args(
        ["--no-timeline"],
        {"AMVFX_RESOLVE_TIMELINE": "yes"})[1] is False
    assert davinci._parse_args(["--bogus", "/job"], {}) == \
        ("/job", False, ["--bogus"])


def test_unique_timeline_name():
    assert davinci._unique_timeline_name([], "AMVFX_a_passes") == \
        "AMVFX_a_passes"
    assert davinci._unique_timeline_name(
        ["AMVFX_a_passes", "AMVFX_a_passes_2"],
        "AMVFX_a_passes") == "AMVFX_a_passes_3"


class _Timeline:
    def __init__(self, name, start=100):
        self._name = name
        self.start = start
        self.tracks = 1
        self.track_names = {}
        self.settings = {}

    def GetName(self):
        return self._name

    def GetTrackCount(self, kind):
        return self.tracks

    def AddTrack(self, kind):
        self.tracks += 1
        return True

    def SetTrackName(self, kind, index, name):
        self.track_names[index] = name
        return True

    def GetStartFrame(self):
        return self.start

    def SetSetting(self, key, value):
        self.settings[key] = value
        return True


class _Pool:
    def __init__(self, existing_timelines=(), append_short=0):
        self.created = []
        self.appended_infos = None
        self.append_short = append_short
        self.existing = list(existing_timelines)

    def CreateEmptyTimeline(self, name):
        timeline = _Timeline(name)
        self.created.append(timeline)
        return timeline

    def AppendToTimeline(self, infos):
        self.appended_infos = infos
        count = len(infos) - self.append_short
        return [object()] * count


class _Project:
    def __init__(self, pool, timelines=()):
        self.pool = pool
        self.timelines = list(timelines)
        self.current = None

    def GetMediaPool(self):
        return self.pool

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, index):
        return self.timelines[index - 1]

    def SetCurrentTimeline(self, timeline):
        self.current = timeline
        return True


def test_build_timeline_stack_stubbed_api(tmp_path):
    job = resolve_seq_job(tmp_path)
    stack = davinci.timeline_stack_plan(job)
    pool = _Pool()
    project = _Project(pool, [_Timeline("AMVFX_shot1_passes")])
    clips = {name: object() for name in ("source", "alpha", "depth")}
    built = davinci.build_timeline_stack(project, pool, clips, stack)
    assert built["problems"] == [] and built["missing"] == []
    assert built["name"] == "AMVFX_shot1_passes_2"  # clash suffixed
    assert built["appended"] == 3
    timeline = built["timeline"]
    assert project.current is timeline
    assert timeline.tracks == 3  # tracks added to fit the stack
    assert timeline.track_names == {1: "AMVFX depth",
                                    2: "AMVFX alpha",
                                    3: "AMVFX source"}
    assert timeline.settings == {"timelineFrameRate": "24"}
    infos = pool.appended_infos
    assert [i["trackIndex"] for i in infos] == [1, 2, 3]
    # Aligned at the timeline start frame, video only, whole clips.
    assert all(i["recordFrame"] == 100 for i in infos)
    assert all(i["mediaType"] == 1 for i in infos)
    assert all("startFrame" not in i and "endFrame" not in i
               for i in infos)
    assert infos[-1]["mediaPoolItem"] is clips["source"]


def test_build_timeline_stack_missing_clip_keeps_gap(tmp_path):
    job = resolve_seq_job(tmp_path)
    stack = davinci.timeline_stack_plan(job)
    pool = _Pool()
    project = _Project(pool)
    clips = {"source": object(), "depth": object()}  # alpha missing
    built = davinci.build_timeline_stack(project, pool, clips, stack)
    assert built["missing"] == ["alpha"]
    # Source stays on V3; nothing shifts down into alpha's track.
    assert [i["trackIndex"] for i in pool.appended_infos] == [1, 3]
    # Short append is a named problem, not a success.
    pool2 = _Pool(append_short=1)
    built2 = davinci.build_timeline_stack(
        _Project(pool2), pool2,
        {n: object() for n in ("source", "alpha", "depth")}, stack)
    assert any("appended 2 of 3" in p for p in built2["problems"])
    # No clips at all: no timeline created.
    pool3 = _Pool()
    built3 = davinci.build_timeline_stack(
        _Project(pool3), pool3, {}, stack)
    assert built3["timeline"] is None and pool3.created == []
    assert built3["problems"]


# --- main(): default bin-only, opt-in stack, dry-run plan ---

class _Clip:
    def __init__(self, path):
        self.path = path

    def GetClipProperty(self, name):
        return self.path if name == "File Path" else None

    def SetClipProperty(self, name, value):
        return True


class _Folder:
    def __init__(self, name):
        self._name = name
        self.subfolders = []
        self.clips = []

    def GetName(self):
        return self._name

    def GetSubFolderList(self):
        return self.subfolders

    def GetClipList(self):
        return self.clips


class _MainPool(_Pool):
    def __init__(self):
        super().__init__()
        self.root = _Folder("root")
        self.current_folder = None

    def GetRootFolder(self):
        return self.root

    def AddSubFolder(self, root, name):
        folder = _Folder(name)
        root.subfolders.append(folder)
        return folder

    def SetCurrentFolder(self, folder):
        self.current_folder = folder

    def ImportMedia(self, paths):
        clips = [_Clip(p) for p in paths]
        self.current_folder.clips.extend(clips)
        return clips


def _install_fake_resolve(monkeypatch, pool):
    project = _Project(pool)
    resolve = types.SimpleNamespace(
        GetProjectManager=lambda: types.SimpleNamespace(
            GetCurrentProject=lambda: project))
    dvr = types.ModuleType("DaVinciResolveScript")
    dvr.scriptapp = lambda name: resolve
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", dvr)
    return project


def test_main_default_bin_only_no_timeline(tmp_path, monkeypatch,
                                           capsys):
    job = resolve_seq_job(tmp_path)
    pool = _MainPool()
    _install_fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    assert pool.created == []  # bin import unchanged by default
    out = capsys.readouterr().out
    assert "imported 3/3 passes" in out
    assert "timeline" not in out.lower().split("imported")[1]


def test_main_timeline_opt_in_stacks(tmp_path, monkeypatch, capsys):
    job = resolve_seq_job(tmp_path)
    pool = _MainPool()
    _install_fake_resolve(monkeypatch, pool)
    assert davinci.main(job, build_timeline=True) == 0
    assert [t.GetName() for t in pool.created] == \
        ["AMVFX_shot1_passes"]
    out = capsys.readouterr().out
    assert "timeline 'AMVFX_shot1_passes' stacked 3" in out
    assert "V3 source" in out


def test_main_dry_run_stack_plan(tmp_path, monkeypatch, capsys):
    job = resolve_seq_job(tmp_path)
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript",
                        raising=False)
    assert davinci.main(job) == 0
    assert "timeline stack" not in capsys.readouterr().out
    assert davinci.main(job, build_timeline=True) == 0
    out = capsys.readouterr().out
    assert "timeline stack: would create timeline " \
           "'AMVFX_shot1_passes' at 24 fps" in out
    assert "V3: source" in out and "V1: depth" in out


def test_version_0_239_0_everywhere():
    assert _read("VERSION").strip() == "0.240.0"
    from amvfx import __version__
    assert __version__ == "0.240.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.240.0" in _read(rel), rel
    assert "(0, 240, 0)" in _read(
        "Blender Export/amvfx_blender_export/__init__.py")
    assert "## v0.238.0" in _read("CHANGELOG.md")
