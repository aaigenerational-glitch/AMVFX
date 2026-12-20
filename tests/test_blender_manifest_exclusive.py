"""Blender manifest-exclusive import + relit + fps (v0.224.0).

Host audit #1: the Blender add-on was the last host still falling
back to stale other-mode output — _pass_files picked the format
with the most frames when the declared format was missing,
_pass_movie fell back to any container, and prefer_mp4 (default
True) loaded a stale movie for a sequence job. The relit pass was
not importable at all, scene fps/frame range were never set from
the manifest, and the EXR compositor button stacked orphan image
nodes on every click.

Declared mode/format/file is now exclusive (mirroring AE/Resolve
v0.216.0 and host_layout.py), missing declared passes are named,
relit follows relight_settings.json and lands on the group Relit
output, build sets scene fps (effective rate, capped) + frame
range, and the EXR nodes replace themselves wired to Viewer (and
Composite when the tree has none of the user's own). bpy is
stubbed just enough to import the module and exercise the
bpy-free helpers — real Blender execution still needs John's
machine.
"""
import json
import math
import os
import sys
import types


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
            self.outputs["Alpha"]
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

    def clear(self):
        self.items = []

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
        self.sockets = []
        self.interface = types.SimpleNamespace(
            new_socket=lambda **kw: self.sockets.append(kw)
            or _Sock(kw["name"]))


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
    sys.path.insert(0, os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..",
        "Blender Export"))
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


def _props(**kw):
    base = dict(prefer_mp4=True, z_depth_strength=0.35,
                z_depth_midlevel=0.5, normal_strength=1.0)
    base.update(kw)
    return types.SimpleNamespace(**base)


# --- sequence jobs: declared format only, stale movie never loads ---

def test_sequence_job_ignores_stale_movie_and_frames(tmp_path):
    job = make_job(
        tmp_path,
        [f"source/frame_{i:04d}.jpg" for i in range(2)]
        + [f"source/frame_{i:04d}.png" for i in range(5)]
        + ["source.mp4", "depth.mp4"]
        + [f"depth/frame_{i:04d}.jpg" for i in range(2)],
        {"frames": 2, "passes": ["source", "depth", "alpha"],
         "exports": {"output_mode": "sequence",
                     "image_format": "jpeg"}})
    manifest = addon._job_manifest(job)
    assert addon._pass_movie(job, "source", manifest) is None
    assert [os.path.basename(f) for f in
            addon._pass_files(job, "source", manifest)] == \
        ["frame_0000.jpg", "frame_0001.jpg"]
    # prefer_mp4 defaults True: it must not resurrect the stale mp4.
    img = addon._load_pass_image(job, "source", 2, True, manifest)
    assert img.source == "SEQUENCE"
    assert img.filepath.endswith("frame_0000.jpg")
    # Missing declared alpha is named, not substituted.
    assert addon._missing_declared_passes(job, manifest) == ["alpha"]
    suffix = addon._missing_declared_suffix(job, manifest)
    assert "alpha/ (jpg sequence)" in suffix
    assert "not substituted" in suffix


def test_sequence_declared_missing_not_substituted(tmp_path):
    job = make_job(
        tmp_path,
        ["source/frame_0000.png", "source.mp4"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "sequence",
                     "image_format": "tiff"}})
    assert addon._load_pass_image(job, "source", 1, True) is None
    assert addon._missing_declared_passes(job) == ["source"]


# --- video jobs: declared file/container only ---

def test_video_job_declared_file_only(tmp_path):
    job = make_job(
        tmp_path,
        ["source.mov", "source.mp4", "source/frame_0000.png",
         "depth.mp4", "depth/frame_0000.png"],
        {"frames": 2, "passes": ["source", "depth"],
         "exports": {"output_mode": "video",
                     "video_container": "mov",
                     "video_files": ["source.mov", "depth.mov"]}})
    manifest = addon._job_manifest(job)
    assert addon._pass_files(job, "source", manifest) == []
    img = addon._load_pass_image(job, "source", 2, False, manifest)
    assert img.source == "MOVIE" and img.filepath.endswith("source.mov")
    # depth.mov missing: stale depth.mp4/sequence do not substitute.
    assert addon._load_pass_image(job, "depth", 2, True,
                                  manifest) is None
    assert addon._missing_declared_passes(job, manifest) == ["depth"]
    assert "depth.mov" in addon._missing_declared_suffix(job, manifest)


def test_video_container_declared_only(tmp_path):
    job = make_job(
        tmp_path / "a", ["source.webm", "source.mp4"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "video",
                     "video_container": "webm"}})
    assert addon._pass_movie(job, "source").endswith("source.webm")
    job = make_job(
        tmp_path / "b", ["source.mp4"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "video",
                     "video_container": "webm"}})
    assert addon._pass_movie(job, "source") is None
    assert addon._missing_declared_passes(job) == ["source"]


def test_video_files_traversal_no_fallback(tmp_path):
    (tmp_path / "outside.mov").write_bytes(b"x")
    job = make_job(
        tmp_path / "job", ["source.mp4"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "video",
                     "video_files": ["../outside.mov"]}})
    assert addon._pass_movie(job, "source") is None


def test_declared_format_without_mode_excludes_other_kind(tmp_path):
    job = make_job(
        tmp_path / "a",
        ["source/frame_0000.jpg", "source.mp4"],
        {"frames": 1, "passes": ["source"],
         "exports": {"image_format": "jpeg"}})
    assert addon._pass_movie(job, "source") is None
    assert addon._load_pass_image(
        job, "source", 1, True).filepath.endswith("frame_0000.jpg")
    job = make_job(
        tmp_path / "b",
        ["source/frame_0000.png", "source.webm"],
        {"frames": 1, "passes": ["source"],
         "exports": {"video_container": "webm"}})
    assert addon._pass_files(job, "source") == []
    assert addon._load_pass_image(
        job, "source", 1, False).filepath.endswith("source.webm")


def test_undeclared_pass_not_imported(tmp_path):
    job = make_job(
        tmp_path,
        ["source/frame_0000.png", "alpha/frame_0000.png"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "sequence",
                     "image_format": "png"}})
    assert addon._load_pass_image(job, "alpha", 1, True) is None
    _ng, loaded = addon.build_group(job, 1, _props())
    assert loaded == ["source"]


def test_legacy_no_manifest_scan_and_toggle(tmp_path):
    job = make_job(
        tmp_path,
        ["source/frame_0000.png", "source/frame_0001.png",
         "source.mp4", "depth.mkv"])
    assert addon._load_pass_image(job, "source", 2, True).source == \
        "MOVIE"
    assert addon._load_pass_image(job, "source", 2, False).source == \
        "SEQUENCE"
    assert addon._load_pass_image(job, "depth", 2, False).source == \
        "MOVIE"
    assert addon._missing_declared_passes(job) == []


def test_exr_mode_no_pass_substitution(tmp_path):
    job = make_job(
        tmp_path / "a", ["source/frame_0000.png", "source.mp4"],
        {"frames": 1, "passes": ["source", "depth"],
         "exports": {"output_mode": "exr"}})
    assert addon._pass_files(job, "source") == []
    assert addon._pass_movie(job, "source") is None
    assert addon._missing_declared_passes(job) == ["source", "depth"]
    job = make_job(
        tmp_path / "b", ["exr/frame_0000.exr"],
        {"frames": 1, "passes": ["source", "depth"],
         "exports": {"output_mode": "exr"}})
    assert addon._missing_declared_passes(job) == []


# --- relit: declared by relight_settings.json, group Relit output ---

def test_relit_sequence_declared_and_wired(tmp_path):
    job = make_job(
        tmp_path,
        ["source/frame_0000.png",
         "relit/frame_0000.tif", "relit/frame_0001.tif",
         "relit/frame_0000.png", "relit.mp4"],
        {"frames": 2, "passes": ["source"],
         "exports": {"output_mode": "sequence",
                     "image_format": "png"}},
        relight={"output_mode": "sequence", "image_format": "tiff",
                 "frames": 2, "fps": 24})
    assert addon.PASS_STYLE["relit"][0] == "sRGB"
    assert "relit" in addon.BUILD_PASSES
    assert addon._pass_movie(job, "relit") is None
    img = addon._load_pass_image(job, "relit", 2, True)
    assert img.source == "SEQUENCE"
    assert img.filepath.endswith("frame_0000.tif")
    ng, loaded = addon.build_group(job, 2, _props())
    assert loaded == ["source", "relit"]
    relit_node = next(n for n in ng.nodes.items
                      if n.name == "AMVFX_relit")
    gout = next(n for n in ng.nodes.items
                if n.type == "NodeGroupOutput")
    assert (relit_node.outputs["Color"],
            gout.inputs["Relit"]) in ng.links.items
    assert addon._missing_declared_passes(job) == []


def test_relit_video_declared_and_missing_named(tmp_path):
    job = make_job(
        tmp_path / "a",
        ["source/frame_0000.png", "relit.webm", "relit.mp4",
         "relit/frame_0000.png"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "sequence",
                     "image_format": "png"}},
        relight={"output_mode": "video", "video_container": "webm"})
    assert addon._pass_files(job, "relit") == []
    img = addon._load_pass_image(job, "relit", 1, False)
    assert img.source == "MOVIE" and img.filepath.endswith("relit.webm")

    job = make_job(
        tmp_path / "b",
        ["source/frame_0000.png", "relit.mp4",
         "relit/frame_0000.png"],
        {"frames": 1, "passes": ["source"],
         "exports": {"output_mode": "sequence",
                     "image_format": "png"}},
        relight={"output_mode": "video", "video_container": "webm"})
    assert addon._load_pass_image(job, "relit", 1, True) is None
    assert addon._missing_declared_passes(job) == ["relit"]
    assert "relit.webm" in addon._missing_declared_suffix(job)
    _ng, loaded = addon.build_group(job, 1, _props())
    assert loaded == ["source"]


def test_relit_legacy_scan(tmp_path):
    job = make_job(tmp_path, ["relit/frame_0000.png",
                              "relit/frame_0001.png"])
    img = addon._load_pass_image(job, "relit", 2, False)
    assert img.source == "SEQUENCE"
    assert addon._missing_declared_passes(job) == []


# --- scene fps + frame range ---

def test_manifest_fps_precedence_and_sanitising():
    assert addon._manifest_fps(
        {"fps": 24, "request": {"export_fps": 12},
         "exports": {"fps": 23.976}}) == 23.976
    assert addon._manifest_fps(
        {"fps": 24, "request": {"export_fps": 12}}) == 12
    assert addon._manifest_fps({"fps": 24}) == 24
    assert addon._manifest_fps({"fps": 9999}) == 240.0
    for bad in (True, 0, -24, float("nan"), float("inf"), "24", None):
        assert addon._manifest_fps(
            {"fps": bad, "exports": {"fps": bad}}) is None, bad
    assert addon._manifest_fps({}) is None
    assert addon._manifest_fps(None) is None


def test_scene_fps_pair_preserves_effective_rate():
    for effective in (24.0, 23.976, 29.97, 12.5, 59.94, 240.0):
        fps, base = addon._scene_fps_pair(effective)
        assert isinstance(fps, int) and 1 <= fps <= 240
        assert math.isclose(fps / base, effective, rel_tol=1e-9)


def test_apply_scene_timing():
    scene = types.SimpleNamespace(
        render=types.SimpleNamespace(fps=30, fps_base=1.0),
        frame_start=10, frame_end=250, frame_current=99)
    fps = addon._apply_scene_timing(
        scene, {"exports": {"fps": 23.976}}, 48)
    assert fps == 23.976
    assert scene.render.fps == 24
    assert math.isclose(scene.render.fps / scene.render.fps_base,
                        23.976, rel_tol=1e-9)
    assert (scene.frame_start, scene.frame_end,
            scene.frame_current) == (1, 48, 1)
    # Undeclared fps: scene rate untouched, range still follows job.
    fps = addon._apply_scene_timing(scene, {}, 12)
    assert fps is None
    assert scene.render.fps == 24
    assert scene.frame_end == 12


# --- EXR compositor: wired, no orphan duplicates on repeat ---

def _tree():
    return types.SimpleNamespace(nodes=_Nodes(), links=_Links())


def test_exr_compositor_wired_and_replaced_on_repeat(tmp_path):
    path = str(tmp_path / "frame_0000.exr")
    tree = _tree()
    node, wired = addon._build_exr_compositor(tree, path, 24)
    assert wired == ["Viewer", "Composite"]
    assert node.name == "AMVFX_EXR_Passes"
    assert node.image.source == "SEQUENCE"
    assert node.frame_duration == 24
    assert node.frame_offset == -1
    names = [n.name for n in tree.nodes.items]
    assert names == ["AMVFX_EXR_Passes", "AMVFX_EXR_Viewer",
                     "AMVFX_EXR_Composite"]
    assert len(tree.links.items) == 2
    # Repeat click: same three nodes, not six orphans.
    node2, wired2 = addon._build_exr_compositor(tree, path, 24)
    assert wired2 == ["Viewer", "Composite"]
    assert [n.name for n in tree.nodes.items] == names
    assert len(tree.links.items) == 4  # 2 old (dead) + 2 new in stub


def test_exr_compositor_keeps_user_composite(tmp_path):
    tree = _tree()
    own = tree.nodes.new("CompositorNodeComposite")
    own.type = "COMPOSITE"
    own.name = "Composite"
    _node, wired = addon._build_exr_compositor(
        tree, str(tmp_path / "frame_0000.exr"), 1)
    assert wired == ["Viewer"]
    assert [n.name for n in tree.nodes.items] == [
        "Composite", "AMVFX_EXR_Passes", "AMVFX_EXR_Viewer"]
    addon._build_exr_compositor(
        tree, str(tmp_path / "frame_0000.exr"), 1)
    assert [n.name for n in tree.nodes.items] == [
        "Composite", "AMVFX_EXR_Passes", "AMVFX_EXR_Viewer"]
