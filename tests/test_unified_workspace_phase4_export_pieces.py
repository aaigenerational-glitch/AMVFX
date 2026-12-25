"""Unified Workspace Phase 4 (v0.307.0): export all pieces.

Composite + per-layer solo (alpha) + overlays + passes + clean
plate/bg depth + relit + graded + stage character/shadow, one
manifest.json (path/kind/layer/blend/opacity/timing/trim/fps/
dimensions) hosts build from, exclusive sequence/video, CLI +
API + Workspace Export panel parity. Honest skipped limits.
"""
import json
import os

import numpy as np
import pytest

from amvfx import export_pieces, host_layout, io_utils, timeline

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")


def make_job(tmp_path, frames=4):
    job = tmp_path / "job"
    job.mkdir()
    passes = ["source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao"]
    for name in passes:
        folder = job / name
        folder.mkdir()
        for i in range(frames):
            img = np.full((24, 32, 3), 0.4, np.float32)
            img[..., 0] = 0.3 + i * 0.05
            if name == "alpha":
                img[:] = 0.0
                img[6:20, 10:22] = 1.0
            io_utils.save_png(
                str(folder / f"frame_{i + 1:04d}.png"), img)
    (job / "manifest.json").write_text(json.dumps({
        "frames": frames, "fps": 24, "resolution": [32, 24],
        "passes": passes, "scene_cuts": [], "warnings": []}))
    return str(job)


@pytest.fixture()
def tl(tmp_path):
    job = make_job(tmp_path)
    out = timeline.build_timeline(job)
    out = timeline.add_overlay(out, {
        "id": "wash", "source": "gradient", "color": "#ff0000",
        "color2": "#0000ff", "blend": "screen", "opacity": 40})
    out = timeline.add_layer(out, timeline.new_layer(
        "grade", "Grade", "adjustment", out["frames"],
        effects=[{"type": "saturation",
                  "params": {"value": 0.2}}]))
    return out


def test_export_all_pieces_manifest_truth(tl, tmp_path):
    out = str(tmp_path / "pieces")
    report = export_pieces.export_pieces(tl, out)
    manifest = json.loads(
        open(os.path.join(out, "manifest.json")).read())
    assert manifest["kind"] == "amvfx-export-pieces"
    ids = [p["id"] for p in manifest["pieces"]]
    # Order: composite, layers bottom->top, passes, clean, graded,
    # stage. Relight layer solo doubles as the relit piece.
    assert ids[0] == "composite"
    for expected in ("layer-source", "layer-relight",
                     "layer-wash", "pass-alpha", "pass-depth",
                     "pass-normal", "pass-basecolor",
                     "pass-roughness", "pass-metallic",
                     "pass-specular", "pass-ao", "clean-plate",
                     "bg-depth", "graded", "stage-character",
                     "stage-shadow"):
        assert expected in ids, ids
    assert ids.index("layer-source") < ids.index("layer-relight") \
        < ids.index("layer-wash")
    # Effect/adjustment cannot solo: named, graded carries it.
    skipped = {s["piece"]: s["reason"]
               for s in manifest["skipped"]}
    assert "cannot render solo" in skipped["layer-grade"]
    for piece in manifest["pieces"]:
        for key in ("path", "kind", "layer", "blend", "opacity",
                    "start_frame", "in_frame", "duration_frames",
                    "trim", "fps", "width", "height", "frames"):
            assert key in piece, (piece["id"], key)
        assert piece["fps"] == 24.0
        assert (piece["width"], piece["height"]) == (32, 24)
        assert piece["frames"] == 4
        folder = os.path.join(out, piece["id"])
        assert sorted(os.listdir(folder)) == [
            f"frame_{i + 1:04d}.png" for i in range(4)]
    wash = next(p for p in manifest["pieces"]
                if p["id"] == "layer-wash")
    assert wash["blend"] == "screen" and wash["opacity"] == 40
    assert report["host_layouts"]["chain"]


def test_solo_alpha_and_shadow_direction(tl, tmp_path):
    import cv2
    out = str(tmp_path / "pieces")
    export_pieces.export_pieces(
        tl, out, groups=["layers", "stage"])
    char = cv2.imread(os.path.join(
        out, "stage-character", "frame_0001.png"),
        cv2.IMREAD_UNCHANGED)
    assert char.shape[2] == 4
    assert char[0, 0, 3] == 0 and char[12, 16, 3] == 255
    shadow = cv2.imread(os.path.join(
        out, "stage-shadow", "frame_0001.png"),
        cv2.IMREAD_UNCHANGED)
    assert shadow[..., 3].max() > 0
    assert shadow[..., :3].max() == 0  # black RGBA


def test_host_builder_consumes_manifest(tl, tmp_path):
    out = str(tmp_path / "pieces")
    export_pieces.export_pieces(tl, out)
    chain = host_layout.manifest_chain_plan(out)
    names = [r["name"] for r in host_layout._chain_rows(chain)]
    assert names.index("Source") < names.index("Relight") \
        < names.index("wash") if "wash" in names else True
    wash = next(r for r in chain["rows"]
                if r["name"] in ("wash", "Wash"))
    assert wash["blend"] == "screen"
    assert wash["opacity"] == pytest.approx(0.4)
    assert wash["duration_frames"] == 4
    fusion = open(os.path.join(
        out, "AMVFX_Fusion.setting")).read()
    nuke = open(os.path.join(out, "AMVFX_Nuke.nk")).read()
    assert "AMVFX_layer_source" in fusion
    assert "Merge" in fusion and "Merge2" in nuke
    assert "layer-wash/frame_%04d.png" in fusion.replace(
        os.sep, "/")


def test_exclusive_video_and_named_alpha_limit(tl, tmp_path):
    out = str(tmp_path / "pieces-video")
    report = export_pieces.export_pieces(
        tl, out, groups=["composite", "stage"],
        output_mode="video")
    assert os.path.isfile(os.path.join(out, "composite.mp4"))
    assert not os.path.isdir(os.path.join(out, "composite"))
    char = next(p for p in report["pieces"]
                if p["id"] == "stage-character")
    assert char["alpha"] is False
    assert any("carries no alpha" in n for n in char["notes"])


def test_groups_validation_and_inside_job_refused(tl, tmp_path):
    with pytest.raises(ValueError, match="unknown piece group"):
        export_pieces.export_pieces(
            tl, str(tmp_path / "x"), groups=["nope"])
    with pytest.raises(ValueError, match="inside the job"):
        export_pieces.export_pieces(
            tl, os.path.join(tl["job_dir"], "pieces"))
    with pytest.raises(ValueError, match="exclusive"):
        export_pieces.export_pieces(
            tl, str(tmp_path / "y"), output_mode="both")


def test_cli_and_api_parity(tl, tmp_path, capsys):
    from amvfx import cli, desktop_api
    tl_path = str(tmp_path / "tl.json")
    timeline.save_timeline(tl, tl_path)
    out = str(tmp_path / "cli-pieces")
    rc = cli.timeline_main(
        ["export-pieces", tl_path, "-o", out,
         "--groups", "composite,passes"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pieces"][0]["id"] == "composite"
    assert "export-pieces" in desktop_api.JOB_KINDS
    assert "export-pieces" in desktop_api.CANCELLABLE_KINDS
    status, payload = desktop_api.handle(
        "POST", "/api/timeline/export-pieces", {})
    assert status == 400


def test_workspace_export_panel():
    assert 'data-ws-mode="export"' in HTML
    assert 'data-ws-panel="export"' in HTML
    assert 'data-ws-left="export"' in HTML
    for group in export_pieces.PIECE_GROUPS:
        assert f'data-ws-piece="{group}"' in HTML
    assert 'id="ws-export-mode"' in HTML
    assert 'id="ws-export-dest"' in HTML
    assert 'id="ws-export-status"' in HTML
    assert "function initWorkspacePhase4" in JS
    assert "/api/timeline/export-pieces" in JS
    assert 'setWorkspaceMode("export")' in JS
    # Centre invariant untouched by the new mode
    centre = HTML[HTML.index('id="ws-centre"'):]
    centre = centre[:centre.index('id="ws-right"')]
    assert "export" not in centre.lower()


def test_version():
    assert _read("VERSION").strip() == "0.307.0"
    assert '__version__ = "0.307.0"' in _read(
        "amvfx", "__init__.py")
