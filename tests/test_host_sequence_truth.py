"""Host sequence/animation truth (v0.189.0 anchor bundle).

Blender: slotted actions (4.4+) moved F-curves into channelbags and
5.0 removed action.fcurves — every Animate button and the dimmer
fades crashed on current Blender (strip.channelbag is a method, not
the collection). Image sequences starting at frame_0000 played one
frame late (no frame_offset) and requested a nonexistent last file.
Camera-from-plate treated the horizontal FOV as vertical, cropping
a landscape plate to ~62% of its height. EXR compositor used the
removed scene.use_nodes/node_tree and plain sorted().

Resolve: no folder picker from Workspace > Scripts (dead on
arrival), manifest/export fps never applied to sequence clips, and
re-running duplicated every clip in the reused bin.

Core: Stage bright/rim colour collapsed to the plate mean on
flat/dark plates; cast-shadow direction ignored the cos(elevation)
projection; huge-int/inf relight settings crashed sanitisation with
raw OverflowError.

Real Blender/Resolve host execution still needs John's machine;
bpy/Resolve are stubbed faithfully to the documented APIs.
"""
import importlib.util
import json
import math
import os
import sys
import types

import numpy as np
import pytest

from amvfx import character_stage as cs
from amvfx import relight

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    bpy.data = types.SimpleNamespace()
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


def _load_resolve():
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve_truth",
        os.path.join(ROOT, "DaVinci", "AMVFX_Resolve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- Blender slotted actions -------------------------------------------

class _FC:
    def __init__(self, data_path):
        self.data_path = data_path
        self.keyframe_points = [types.SimpleNamespace(
            interpolation="BEZIER")]


class _Coll(list):
    def remove(self, fc):
        super().remove(fc)


def _slotted_anim(paths):
    """Blender 5.x shape: no action.fcurves; strip.channelbag is a
    method, strip.channelbags the collection."""
    coll = _Coll(_FC(p) for p in paths)
    bag = types.SimpleNamespace(fcurves=coll)
    strip = types.SimpleNamespace(
        channelbags=[bag],
        channelbag=lambda slot, ensure=False: bag)
    action = types.SimpleNamespace(
        layers=[types.SimpleNamespace(strips=[strip])],
        slots=[object()])
    assert not hasattr(action, "fcurves")
    return types.SimpleNamespace(action=action,
                                 action_slot=action.slots[0]), coll


def test_slotted_action_fcurves_found_and_removable():
    anim, coll = _slotted_anim(["eval_time", "location"])
    bags = addon._action_fcurve_bags(anim)
    assert [fc.data_path for _c, fc in bags] == ["eval_time",
                                                 "location"]
    curve = types.SimpleNamespace(animation_data=anim)
    addon._clear_path_keyframes(curve)
    assert [fc.data_path for fc in coll] == ["location"]


def test_slotted_eval_time_linear_and_dimmer():
    anim, coll = _slotted_anim(["eval_time", "amvfx.master_dimmer"])
    curve = types.SimpleNamespace(animation_data=anim)
    addon._set_eval_time_linear(curve)
    assert coll[0].keyframe_points[0].interpolation == "LINEAR"
    scene = types.SimpleNamespace(animation_data=anim)
    assert [fc.data_path
            for fc in addon._master_dimmer_fcurves(scene)] == \
        ["amvfx.master_dimmer"]


def test_legacy_action_fcurves_still_read():
    coll = _Coll([_FC("eval_time")])
    anim = types.SimpleNamespace(
        action=types.SimpleNamespace(fcurves=coll))
    assert [fc.data_path
            for _c, fc in addon._action_fcurve_bags(anim)] == \
        ["eval_time"]
    assert addon._action_fcurve_bags(None) == []


def test_channelbag_method_form_without_collection():
    coll = _Coll([_FC("eval_time")])
    bag = types.SimpleNamespace(fcurves=coll)
    strip = types.SimpleNamespace(channelbag=lambda slot: bag)
    action = types.SimpleNamespace(
        layers=[types.SimpleNamespace(strips=[strip])],
        slots=[object()])
    anim = types.SimpleNamespace(action=action, action_slot=None)
    assert len(addon._action_fcurve_bags(anim)) == 1


# ---- Blender sequence offset + camera distance -------------------------

def _img(path, source="SEQUENCE"):
    return types.SimpleNamespace(filepath=path, source=source)


def test_sequence_frame_offset():
    assert addon._sequence_frame_offset(
        _img("/job/source/frame_0000.png")) == -1
    assert addon._sequence_frame_offset(
        _img("/job/source/frame_0100.png")) == 99
    assert addon._sequence_frame_offset(
        _img("/job/source.mp4", "MOVIE")) == 0
    user = types.SimpleNamespace()
    addon._apply_image_user(user, _img("/j/frame_0000.png"), 48)
    assert (user.frame_duration, user.frame_start,
            user.frame_offset, user.use_auto_refresh) == \
        (48, 1, -1, True)


def test_camera_distance_frames_plate_height():
    # 1920x1080, 50mm/36mm sensor: angle_x = 2*atan(18/50)
    angle_x = 2 * math.atan(18.0 / 50.0)
    dist = addon._camera_distance(angle_x, 1920, 1080)
    assert dist == pytest.approx(5.43, abs=0.02)
    # visible half-height at the plate covers the 1.1 margin
    assert dist * math.tan(angle_x / 2) * 1080 / 1920 == \
        pytest.approx(1.1)
    assert addon._camera_distance(angle_x, 1000, 1000) == \
        pytest.approx(1.1 / math.tan(angle_x / 2))


def test_bl_info_version_matches_app():
    version = open(os.path.join(ROOT, "VERSION")).read().strip()
    assert addon.bl_info["version"] == tuple(
        int(x) for x in version.split("."))


# ---- Resolve ------------------------------------------------------------

def _write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class _Clip:
    def __init__(self, path=None):
        self.path = path
        self.props = {}

    def GetClipProperty(self, name):
        return self.path if name == "File Path" else None

    def SetClipProperty(self, name, value):
        self.props[name] = value
        return True


class _Folder:
    def __init__(self, name, clips=()):
        self._name, self.clips = name, list(clips)

    def GetName(self):
        return self._name

    def GetClipList(self):
        return self.clips

    def GetSubFolderList(self):
        return getattr(self, "subfolders", [])


class _Pool:
    def __init__(self, folder):
        self.folder = folder
        self.imported_paths = None

    def GetRootFolder(self):
        root = _Folder("root")
        root.subfolders = [self.folder]
        return root

    def AddSubFolder(self, _root, name):
        return _Folder(name)

    def SetCurrentFolder(self, folder):
        self.current = folder

    def ImportMedia(self, paths):
        self.imported_paths = list(paths)
        clips = [_Clip(p) for p in paths]
        self.folder.clips.extend(clips)
        return clips


def _fake_resolve(monkeypatch, pool):
    proj = types.SimpleNamespace(GetMediaPool=lambda: pool)
    resolve = types.SimpleNamespace(
        GetProjectManager=lambda: types.SimpleNamespace(
            GetCurrentProject=lambda: proj))
    module = types.ModuleType("DaVinciResolveScript")
    module.scriptapp = lambda _n: resolve
    monkeypatch.setitem(sys.modules, "DaVinciResolveScript", module)


def _seq_job(tmp_path, manifest_extra=None):
    job = str(tmp_path / "job")
    for name in ("source", "alpha"):
        for i in range(3):
            _write(f"{job}/{name}/frame_{i:04d}.png")
    manifest = {"passes": ["source", "alpha"], "fps": 24,
                "exports": {"output_mode": "sequence",
                            "image_format": "png", "fps": 23.976}}
    manifest.update(manifest_extra or {})
    _write(f"{job}/manifest.json", json.dumps(manifest).encode())
    return job


def test_resolve_picker_fallback_and_cancel(tmp_path, monkeypatch,
                                            capsys):
    davinci = _load_resolve()
    job = _seq_job(tmp_path)
    monkeypatch.delenv("AMVFX_JOB_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["AMVFX_Resolve.py"])
    monkeypatch.setattr(davinci, "_pick_job_dir", lambda: job)
    assert davinci.main() == 0  # dry-run, no Resolve API
    assert "23.976 fps" in capsys.readouterr().out
    monkeypatch.setattr(davinci, "_pick_job_dir", lambda: "")
    assert davinci.main() == 1
    assert "no job folder picked" in capsys.readouterr().out


def test_resolve_fps_applied_and_rerun_dedupes(tmp_path, monkeypatch,
                                               capsys):
    davinci = _load_resolve()
    job = _seq_job(tmp_path)
    assert davinci.job_import_plan(job)["fps"] == 23.976
    folder = _Folder(davinci.bin_name(job))
    pool = _Pool(folder)
    _fake_resolve(monkeypatch, pool)
    assert davinci.main(job) == 0
    assert len(pool.imported_paths) == 2
    assert [c.props.get("FPS") for c in folder.clips] == \
        ["23.976", "23.976"]
    # Re-run after relighting: nothing duplicated.
    pool.imported_paths = None
    assert davinci.main(job) == 0
    assert pool.imported_paths is None  # ImportMedia never called
    out = capsys.readouterr().out
    assert "already in bin" in out and "imported 2/2" in out


def test_resolve_fps_recovery_and_garbage(tmp_path):
    davinci = _load_resolve()
    job = _seq_job(tmp_path, {"fps": 24, "exports": {
        "output_mode": "sequence", "image_format": "png"},
        "request": {"export_fps": 29.97}})
    assert davinci.job_import_plan(job)["fps"] == 29.97
    assert davinci._manifest_fps({"fps": float("nan")}) is None
    assert davinci._manifest_fps({"fps": 10 ** 400}) == 240.0
    assert davinci._manifest_fps({}) is None


def test_resolve_empty_nonfirst_frame_named(tmp_path):
    davinci = _load_resolve()
    job = str(tmp_path / "job")
    _write(f"{job}/source/frame_0000.png")
    _write(f"{job}/source/frame_0001.png", b"")
    _write(f"{job}/source/frame_0002.png")
    plan = davinci.job_import_plan(job)
    assert any("frame_0001.png" in p and "empty" in p
               for p in plan["problems"])


# ---- Core ---------------------------------------------------------------

def test_stage_bright_colour_on_flat_dark_plate():
    plate = np.zeros((100, 100, 3), np.float32)
    plate[:5, :] = [1, 0, 0]  # 5% pure-red light source
    s = cs.sample_plate(plate)
    assert s["bright_color"][0] > 0.9
    flat = cs.sample_plate(np.full((10, 10, 3), 0.5, np.float32))
    assert flat["bright_color"] == pytest.approx([0.5, 0.5, 0.5])
    half = np.zeros((10, 10, 3), np.float32)
    half[:5] = 1.0
    assert cs.sample_plate(half)["bright_color"] == \
        pytest.approx([1.0, 1.0, 1.0])


def test_cast_shadow_elevation_projection():
    depth = np.full((200, 200), 0.2, np.float32)
    depth[90:110, 90:110] = 0.9  # near occluder block
    overhead = relight.Light(azimuth=90, elevation=80)
    shadow = relight._cast_shadow(depth, overhead, 1.0)
    # Shadow falls mostly straight down, not diagonally down-left.
    assert shadow[112, 100] < 0.9
    assert shadow[112, 88] > shadow[112, 100]
    frontal = relight.Light(azimuth=0, elevation=10)
    fshadow = relight._cast_shadow(depth, frontal, 1.0)
    steep = relight.Light(azimuth=0, elevation=80)
    sshadow = relight._cast_shadow(depth, steep, 1.0)
    # Near-frontal light casts a much shorter/weaker shadow below.
    assert fshadow[118, 100] > sshadow[118, 100]


def test_relight_huge_int_and_inf_clamped_not_crash():
    s = relight.RelightSettings.from_dict(
        {"lights": [{"name": "key", "intensity": 10 ** 400}]})
    key = [l for l in s.lights if l.name == "key"][0]
    assert key.intensity == relight._LIGHT_RANGES["intensity"][1]
    assert s.adjustments
    assert relight.RelightSettings.from_dict(
        {"cel_steps": float("inf")}).cel_steps == 6
    assert relight.RelightSettings.from_dict(
        {"cel_steps": float("-inf")}).cel_steps == 0
    assert relight.hex_to_rgb((10 ** 400, 0, 0)) == (1.0, 0.0, 0.0)
    out = relight.apply_overrides(
        relight.RelightSettings(),
        ["key.intensity=" + "1" + "0" * 400])
    assert [l for l in out.lights
            if l.name == "key"][0].intensity == \
        relight._LIGHT_RANGES["intensity"][1]
