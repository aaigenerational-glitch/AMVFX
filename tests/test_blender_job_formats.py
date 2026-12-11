"""Blender add-on job-format parity (v0.145.0).

Generate's Output Module writes exclusive modes — PNG/JPEG/TIFF
sequences, per-pass movies in MP4/MOV/MKV/WebM, or multi-layer EXR —
but the Blender add-on only ever looked for PNG sequences and
<pass>.mp4, so a JPEG/TIFF sequence job or a ProRes/VP9 video job
built an empty plate that still claimed the manifest's passes, a
video-only job loaded nothing when the "prefer MP4" toggle was off,
an EXR-primary job failed with a misleading "no source plate", and
frame_10000 sorted before frame_9999.

The add-on ships standalone (no amvfx import), so its format tables
are duplicated there and pinned to the engine's here. bpy is stubbed
just enough to import the module and exercise the loading helpers —
real Blender execution still needs John's machine.
"""
import json
import os
import sys
import types
from collections import defaultdict

import pytest

from amvfx import io_utils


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
    saved = {k: sys.modules.get(k) for k in ("bpy", "bpy.props",
                                             "bpy.types")}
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


def make_job(tmp_path, files, manifest=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    for rel in files:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    if manifest is not None:
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return str(tmp_path)


def test_format_tables_pinned_to_engine():
    assert addon.SEQUENCE_FORMAT_EXTS == io_utils.IMAGE_FORMATS
    assert addon.VIDEO_EXTS == tuple(
        "." + c for c in io_utils.VIDEO_CONTAINERS)


@pytest.mark.parametrize("fmt,ext", [("jpeg", ".jpg"), ("tiff", ".tif"),
                                     ("png", ".png")])
def test_sequence_formats_load(tmp_path, fmt, ext):
    job = make_job(
        tmp_path, [f"source/frame_{i:04d}{ext}" for i in range(3)],
        {"frames": 3, "passes": ["source"],
         "exports": {"output_mode": "sequence", "image_format": fmt}})
    img = addon._load_pass_image(job, "source", 3, True)
    assert img is not None and img.source == "SEQUENCE"
    assert img.filepath.endswith("frame_0000" + ext)


def test_declared_format_wins_over_stale_frames(tmp_path):
    files = [f"source/frame_{i:04d}.png" for i in range(5)] + \
            [f"source/frame_{i:04d}.jpg" for i in range(2)]
    job = make_job(tmp_path, files,
                   {"frames": 2, "passes": ["source"],
                    "exports": {"output_mode": "sequence",
                                "image_format": "jpeg"}})
    files_found = addon._pass_files(job, "source",
                                    addon._job_manifest(job))
    assert [os.path.basename(f) for f in files_found] == \
        ["frame_0000.jpg", "frame_0001.jpg"]


def test_dominant_format_without_manifest(tmp_path):
    files = ["source/frame_0000.png"] + \
            [f"source/frame_{i:04d}.tif" for i in range(3)]
    job = make_job(tmp_path, files)
    found = addon._pass_files(job, "source")
    assert len(found) == 3 and found[0].endswith(".tif")


@pytest.mark.parametrize("container", ["mov", "webm", "mkv", "mp4"])
def test_movie_containers_load_from_manifest(tmp_path, container):
    job = make_job(
        tmp_path, [f"source.{container}", f"depth.{container}"],
        {"frames": 3, "passes": ["source", "depth"],
         "exports": {"output_mode": "video",
                     "video_container": container,
                     "video_files": [f"source.{container}",
                                     f"depth.{container}"]}})
    img = addon._load_pass_image(job, "depth", 3, True)
    assert img is not None and img.source == "MOVIE"
    assert img.filepath.endswith(f"depth.{container}")


def test_video_only_job_loads_with_toggle_off(tmp_path):
    job = make_job(tmp_path, ["source.mov"],
                   {"frames": 3, "passes": ["source"],
                    "exports": {"output_mode": "video",
                                "video_container": "mov",
                                "video_files": ["source.mov"]}})
    img = addon._load_pass_image(job, "source", 3, False)
    assert img is not None and img.source == "MOVIE"


def test_toggle_only_breaks_ties(tmp_path):
    files = [f"source/frame_{i:04d}.png" for i in range(2)] + \
            ["source.mp4"]
    job = make_job(tmp_path, files,
                   {"frames": 2, "passes": ["source"], "exports": {}})
    assert addon._load_pass_image(job, "source", 2, True).source == \
        "MOVIE"
    assert addon._load_pass_image(job, "source", 2, False).source == \
        "SEQUENCE"


def test_movie_filesystem_fallback_and_declared_container(tmp_path):
    job = make_job(tmp_path, ["source.mp4", "source.webm"],
                   {"frames": 3, "passes": ["source"],
                    "exports": {"output_mode": "video",
                                "video_container": "webm"}})
    assert addon._pass_movie(job, "source",
                             addon._job_manifest(job)).endswith(
                                 "source.webm")
    job2 = make_job(tmp_path / "b", ["depth.mkv"])
    assert addon._pass_movie(job2, "depth").endswith("depth.mkv")


def test_manifest_movie_path_traversal_rejected(tmp_path):
    outside = tmp_path / "outside.mov"
    outside.write_bytes(b"x")
    job = make_job(tmp_path / "job", [],
                   {"frames": 1, "passes": ["source"],
                    "exports": {"output_mode": "video",
                                "video_files": ["../outside.mov"]}})
    assert addon._pass_movie(job, "source",
                             addon._job_manifest(job)) is None


def test_exr_only_detection(tmp_path):
    exr = [f"exr/frame_{i:04d}.exr" for i in range(2)]
    job = make_job(tmp_path / "a", exr,
                   {"frames": 2, "passes": ["source"],
                    "exports": {"output_mode": "exr",
                                "multilayer_exr": True}})
    assert addon._job_is_exr_only(job)
    # EXR companion beside a real sequence is not EXR-only.
    job = make_job(tmp_path / "b",
                   exr + ["source/frame_0000.png"],
                   {"frames": 2, "passes": ["source"],
                    "exports": {"output_mode": "sequence",
                                "multilayer_exr": True}})
    assert not addon._job_is_exr_only(job)
    # No manifest: EXR folder alone still reads EXR-only.
    job = make_job(tmp_path / "c", exr)
    assert addon._job_is_exr_only(job)
    job = make_job(tmp_path / "d", ["source/frame_0000.png"])
    assert not addon._job_is_exr_only(job)


def test_build_plate_exr_only_message(tmp_path):
    job = make_job(tmp_path, ["exr/frame_0000.exr"],
                   {"frames": 1, "passes": ["source"],
                    "exports": {"output_mode": "exr"}})
    props = types.SimpleNamespace(job_dir=job, prefer_mp4=True)
    context = types.SimpleNamespace(
        scene=types.SimpleNamespace(amvfx=props))
    result, message = addon.build_plate(context)
    assert result is None
    assert "multi-layer EXR" in message
    assert "image sequence or per-pass movies" in message


def test_natural_frame_sort(tmp_path):
    job = make_job(tmp_path, [f"source/frame_{i:04d}.png"
                              for i in (9998, 9999, 10000, 10001)])
    found = [os.path.basename(f)
             for f in addon._pass_files(job, "source")]
    assert found == ["frame_9998.png", "frame_9999.png",
                     "frame_10000.png", "frame_10001.png"]


def test_corrupt_manifest_degrades_to_filesystem(tmp_path):
    job = make_job(tmp_path, ["source/frame_0000.jpg",
                              "source/frame_0001.jpg"])
    (tmp_path / "manifest.json").write_text("{not json")
    assert addon._job_manifest(job) == {}
    img = addon._load_pass_image(job, "source", 2, True)
    assert img is not None and img.source == "SEQUENCE"
    (tmp_path / "manifest.json").write_text('["a", "list"]')
    assert addon._job_manifest(job) == {}


def test_manifest_value_validation():
    assert addon._manifest_frames({"frames": True}) == 1
    assert addon._manifest_frames({"frames": "12"}) == 1
    assert addon._manifest_frames({"frames": -3}) == 1
    assert addon._manifest_frames({"frames": 12}) == 12
    assert addon._manifest_passes(
        {"passes": ["source", "bogus", 7, "depth"]}) == \
        ["source", "depth"]
    assert addon._manifest_passes({"passes": "source"}) == []


def test_build_group_reports_loaded_not_claimed(tmp_path):
    job = make_job(
        tmp_path,
        [f"source/frame_{i:04d}.jpg" for i in range(2)] +
        [f"depth/frame_{i:04d}.jpg" for i in range(2)],
        {"frames": 2, "passes": ["source", "depth", "alpha"],
         "exports": {"output_mode": "sequence",
                     "image_format": "jpeg"}})
    props = types.SimpleNamespace(
        prefer_mp4=True, z_depth_strength=0.35,
        z_depth_midlevel=0.5, normal_strength=1.0)
    ng, loaded = addon.build_group(job, 2, props,
                                   addon._job_manifest(job))
    # alpha is claimed by the manifest but its files are missing.
    assert loaded == ["source", "depth"]
