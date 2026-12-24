"""Phase 6: bg depth mesh + Blender Cycles build + AE Z-Stack v2.
WIP-labelled until John's Blender/AE verifies; mock-bpy only."""
import json
import os
import sys
import types

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from amvfx import depth_mesh, io_utils  # noqa: E402

WIP = "WIP - experimental, may not work yet"


def _job(tmp_path, frames=2, h=48, w=64):
    job = tmp_path / "job"
    yy, xx = np.mgrid[0:h, 0:w]
    alpha = (((xx - w / 2) / 10) ** 2
             + ((yy - h / 2) / 16) ** 2 < 1).astype(np.float32)
    depth = np.clip(0.3 + 0.4 * xx / w, 0, 1).astype(np.float32)
    depth = np.where(alpha > 0.5, 0.9, depth).astype(np.float32)
    src = np.dstack([xx / w, yy / h,
                     np.full((h, w), 0.4)]).astype(np.float32)
    src[alpha > 0.5] = (0.9, 0.2, 0.2)
    for name, img in (("source", src), ("alpha", alpha),
                      ("depth", depth)):
        folder = job / name
        folder.mkdir(parents=True)
        for i in range(frames):
            if img.ndim == 3:
                io_utils.save_png(str(folder / f"frame_{i:04d}.png"),
                                  img)
            else:
                io_utils.save_png(
                    str(folder / f"frame_{i:04d}.png"),
                    np.dstack([img] * 3))
    (job / "manifest.json").write_text(json.dumps(
        {"fps": 24, "frames": frames}))
    return str(job)


def test_grid_mesh_geometry_and_decimation():
    depth = np.linspace(0, 1, 40 * 60).reshape(40, 60)
    mesh = depth_mesh.depth_to_grid_mesh(depth, step=4)
    stats = depth_mesh.validate_mesh(mesh)
    assert stats["vertices"] == 11 * 16  # rows/cols incl. edges
    assert stats["faces"] == 10 * 15 * 2
    assert stats["uv_min"] == [0.0, 0.0]
    assert stats["uv_max"] == [1.0, 1.0]
    assert stats["mean_face_normal_z"] > 0  # toward camera
    assert stats["degenerate_faces"] == 0
    fine = depth_mesh.depth_to_grid_mesh(depth, step=1)
    assert len(fine["vertices"]) == 40 * 60
    with pytest.raises(ValueError):
        depth_mesh.depth_to_grid_mesh(depth, step=0)
    with pytest.raises(ValueError):
        depth_mesh.depth_to_grid_mesh(np.full((4, 4), np.nan))


def test_character_extrude_and_plane():
    h, w = 40, 60
    yy, xx = np.mgrid[0:h, 0:w]
    alpha = (((xx - 30) / 8) ** 2 + ((yy - 20) / 12) ** 2
             < 1).astype(float)
    depth = np.full((h, w), 0.8)
    extruded = depth_mesh.character_mesh(alpha, depth, step=2)
    stats = depth_mesh.validate_mesh(extruded)
    plane = depth_mesh.character_mesh(alpha, depth, step=2,
                                      mode="plane")
    assert stats["vertices"] == 2 * len(plane["vertices"])
    assert stats["faces"] > len(plane["faces"]) * 2  # sides added
    # Convex bulge: front centre nearer camera than front edge.
    front = extruded["vertices"][:len(plane["vertices"])]
    assert front[:, 2].max() > front[:, 2].min()
    with pytest.raises(ValueError, match="silhouette is empty"):
        depth_mesh.character_mesh(np.zeros((h, w)), depth)


def test_export_writes_meshes_script_and_manifest(tmp_path):
    job = _job(tmp_path)
    out = depth_mesh.export_depth_mesh(job, step=4)
    assert out["wip"] == WIP
    for key in ("bg_obj", "bg_ply", "character_obj",
                "character_ply", "clean_plate",
                "character_texture", "blender_script", "manifest"):
        assert os.path.isfile(os.path.join(out["out_dir"],
                                           out["files"][key])), key
    obj = open(os.path.join(out["out_dir"],
                            "background_mesh.obj")).read()
    assert WIP in obj and "\nvt " in obj and "\nvn " in obj
    assert out["background_mesh"]["mean_face_normal_z"] > 0
    assert out["render"]["engine"] == "CYCLES"
    assert [l["name"] for l in out["lights"]] == [
        "key", "fill", "rim"]
    assert "not a true" in out["ae_zstack_v2"]["limit"] or \
        "no true mesh" in out["ae_zstack_v2"]["limit"] or \
        "cannot displace" in out["ae_zstack_v2"]["limit"]
    script = open(os.path.join(out["out_dir"],
                               "build_blender_scene.py")).read()
    assert WIP in script and "CYCLES" in script


def test_blender_script_mock_bpy(tmp_path):
    job = _job(tmp_path)
    out = depth_mesh.export_depth_mesh(job, step=8)
    calls = []

    class Any:
        def __init__(self, name=""):
            self._name = name
            self.name = name
            self.use_nodes = False
            self.node_tree = self
            class Nodes(dict):
                def new(self, type=None):
                    return Any("texnode")
            self.nodes = Nodes({"Principled BSDF": self})
            self.inputs = {k: types.SimpleNamespace(
                default_value=None)
                for k in ("Base Color", "Alpha", "Roughness")}
            self.outputs = {"Color": object(), "Alpha": object()}
            self.links = self
            self.materials = []
            self.data = self
            self.cycles = types.SimpleNamespace()
            self.render = types.SimpleNamespace()
            self.collection = types.SimpleNamespace(
                objects=types.SimpleNamespace(
                    link=lambda o: calls.append(("link", o.name))))

        def __call__(self, *a, **k):
            calls.append((self._name, a, k))
            return Any(self._name)

        def __getattr__(self, item):
            return Any(item)

        def new(self, *a, **k):
            calls.append(("new", a, k))
            return Any(k.get("name", "new"))

        def load(self, path):
            calls.append(("load_image", path))
            return Any("image")

        def append(self, item):
            self.materials.append(item)

    bpy = types.ModuleType("bpy")
    bpy.data = types.SimpleNamespace(
        objects=[], materials=Any("materials"),
        images=Any("images"), lights=Any("lights"),
        cameras=Any("cameras"))
    # objects needs set() + iteration semantics for _import_obj.
    class Objects(list):
        def new(self, name=None, object_data=None):
            obj = Any(name or "obj")
            self.append(obj)
            return obj
    bpy.data.objects = Objects()
    bpy.ops = types.SimpleNamespace(
        wm=types.SimpleNamespace(
            obj_import=lambda filepath: bpy.data.objects.append(
                Any("imported"))))
    bpy.context = types.SimpleNamespace(
        scene=Any("scene"), collection=Any("collection"))
    script = os.path.join(out["out_dir"], "build_blender_scene.py")
    namespace = {"__file__": script, "__name__": "build_test"}
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = bpy
    try:
        exec(compile(open(script).read(), script, "exec"),
             namespace)
        meta = namespace["build"]()
    finally:
        if old is None:
            del sys.modules["bpy"]
        else:
            sys.modules["bpy"] = old
    assert meta["kind"] == "amvfx-depth-mesh"
    names = [o.name for o in bpy.data.objects]
    assert "AMVFX_BackgroundMesh" in names
    assert "AMVFX_Character" in names
    assert "AMVFX_Camera" in names
    assert {"AMVFX_key", "AMVFX_fill", "AMVFX_rim"} <= set(names)
    scene = bpy.context.scene
    assert scene.render.engine == "CYCLES"
    assert scene.cycles.samples == 128


def test_cli_and_api(tmp_path, capsys):
    from amvfx import cli, desktop_api
    job = _job(tmp_path)
    assert cli.main(["depth-mesh", job, "--step", "8"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["kind"] == "amvfx-depth-mesh"
    code, body = desktop_api.handle(
        "POST", "/api/depth-mesh", {"job_dir": job, "step": 8})
    assert code == 200 and body["wip"] == WIP


def test_ae_and_ui_doorways():
    host = open(os.path.join(
        ROOT, "AE/cep-extension/host/AMVFX_Host.jsx")).read()
    assert "amvfxBuildZStackV2Json" in host
    assert "not a true mesh" in host and WIP in host
    cep = open(os.path.join(
        ROOT, "AE/cep-extension/client/main.js")).read()
    assert "zstackV2" in cep and "depth-mesh" in cep
    panel = open(os.path.join(ROOT, "AE/AMVFX_Panel.jsx")).read()
    assert "btnZStackV2" in panel and WIP in panel
    # ScriptUI previously called an undefined builder.
    assert "amvfxBuildZStackJson(" not in panel
    html = open(os.path.join(
        ROOT, "desktop/renderer/index.html")).read()
    assert "rel-depth-mesh-group" in html and WIP in html
    assert "stage-depth-mesh" in html
    app = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
    assert "/api/depth-mesh" in app
    blender = open(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/__init__.py")
    ).read()
    assert "amvfx.build_depth_mesh_scene" in blender
    assert WIP in blender
