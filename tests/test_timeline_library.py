"""Timeline model + library + overlays (v0.252.0).

Build from a synthetic manifest job, edit operations, blend-mode
numerics, render honouring split/cut segment settings, overlay
blend in the relight engine, library roundtrip in a tmp user
dir, path-traversal refusal, desktop API routes, CLI.
"""
import json
import os

import numpy as np
import pytest

from amvfx import desktop_api, io_utils, relight, timeline
from amvfx import timeline_library


def make_job(tmp_path, frames=6, cuts=(3,)):
    job = tmp_path / "job"
    job.mkdir()
    values = {"source": 0.4, "alpha": 1.0, "depth": 0.6,
              "normal": 0.5}
    for name, value in values.items():
        folder = job / name
        folder.mkdir()
        for i in range(frames):
            img = np.full((16, 20, 3), value, np.float32)
            img[..., 0] = value + i * 0.03
            io_utils.save_png(
                str(folder / f"frame_{i + 1:04d}.png"), img)
    # A stray pass folder the manifest does NOT claim must not
    # become a layer (manifest-exclusive build).
    stray = job / "roughness"
    stray.mkdir()
    io_utils.save_png(str(stray / "frame_0001.png"),
                      np.zeros((16, 20, 3), np.float32))
    (job / "manifest.json").write_text(json.dumps({
        "frames": frames, "fps": 24, "resolution": [20, 16],
        "passes": ["source", "alpha", "depth", "normal", "ao"],
        "scene_cuts": list(cuts), "warnings": ["manifest warning"],
    }))
    return str(job)


@pytest.fixture()
def job(tmp_path):
    return make_job(tmp_path)


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    path = tmp_path / "user"
    monkeypatch.setenv("AMVFX_USER_DIR", str(path))
    return path


# ---- build -------------------------------------------------------
def test_build_from_manifest(job):
    tl = timeline.build_timeline(job)
    assert tl["kind"] == "amvfx-timeline" and tl["schema"] == 1
    assert tl["frames"] == 6 and tl["fps"] == 24.0
    assert (tl["width"], tl["height"]) == (20, 16)
    assert tl["scene_cuts"] == [3]
    ids = [layer["id"] for layer in tl["layers"]]
    # Guide passes (manifest order), source hero, relight on top.
    assert ids == ["pass-alpha", "pass-depth", "pass-normal",
                   "pass-ao", "source", "relight"]
    assert all(layer["guide"] for layer in tl["layers"][:4])
    assert timeline.get_layer(tl, "source")["kind"] == "source"
    relight_layer = timeline.get_layer(tl, "relight")
    assert relight_layer["relight_settings"]["lights"]
    assert tl["lights"] == relight_layer["relight_settings"][
        "lights"]
    assert tl["ambient"]["intensity"] == pytest.approx(0.22)
    assert "manifest warning" in tl["warnings"]
    missing = {m["pass"]: m["reason"] for m in tl["missing"]}
    assert "no sequence" in missing["ao"]       # claimed, absent
    assert "not generated" in missing["basecolor"]
    assert "roughness" in missing  # on disk but not claimed
    assert timeline.validate_timeline(tl)["ok"]


def test_build_requires_manifest(tmp_path):
    with pytest.raises(ValueError, match="manifest"):
        timeline.build_timeline(str(tmp_path))


def test_build_with_settings(job):
    tl = timeline.build_timeline(
        job, relight_settings={"exposure": 2.0, "bogus": 1})
    assert tl["relight_settings"]["exposure"] == 2.0
    assert any("bogus" in w for w in tl["warnings"])


# ---- editing -----------------------------------------------------
def test_split_trim_duplicate_reorder_delete(job):
    tl = timeline.build_timeline(job)
    split = timeline.split_layer(tl, "relight", 3)
    left = timeline.get_layer(split, "relight")
    right = timeline.get_layer(split, "relight-b")
    assert (left["start_frame"], left["duration_frames"]) == (0, 3)
    assert (right["start_frame"], right["in_frame"],
            right["duration_frames"]) == (3, 3, 3)
    # Original untouched; segment settings are independent copies.
    assert timeline.get_layer(tl, "relight")["duration_frames"] == 6
    right["relight_settings"]["exposure"] = 0.1
    assert left["relight_settings"]["exposure"] != 0.1
    with pytest.raises(ValueError, match="strictly inside"):
        timeline.split_layer(tl, "relight", 0)
    with pytest.raises(ValueError, match="strictly inside"):
        timeline.split_layer(tl, "relight", 6)

    trimmed = timeline.trim_layer(tl, "source", start_frame=2)
    source = timeline.get_layer(trimmed, "source")
    assert (source["start_frame"], source["in_frame"],
            source["duration_frames"]) == (2, 2, 4)
    slipped = timeline.trim_layer(tl, "source", in_frame=1,
                                  duration_frames=3)
    source = timeline.get_layer(slipped, "source")
    assert (source["start_frame"], source["in_frame"],
            source["duration_frames"]) == (0, 1, 3)
    with pytest.raises(ValueError):
        timeline.trim_layer(tl, "source", duration_frames=0)

    dup = timeline.duplicate_layer(tl, "relight")
    ids = [layer["id"] for layer in dup["layers"]]
    assert ids[-2:] == ["relight", "relight-copy"]
    moved = timeline.reorder_layer(dup, "relight-copy", 0)
    assert moved["layers"][0]["id"] == "relight-copy"
    with pytest.raises(ValueError, match="new_index"):
        timeline.reorder_layer(dup, "relight-copy", 99)
    deleted = timeline.delete_layer(moved, "relight-copy")
    assert "relight-copy" not in [
        layer["id"] for layer in deleted["layers"]]
    with pytest.raises(ValueError, match="no layer"):
        timeline.delete_layer(tl, "nope")


def test_add_overlay_layer(job):
    tl = timeline.build_timeline(job)
    out = timeline.add_overlay(tl, {
        "id": "wash", "source": "gradient", "color": "#ff0000",
        "color2": "#0000ff", "blend": "screen", "opacity": 40})
    layer = out["layers"][-1]
    assert layer["kind"] == "overlay"
    assert layer["blend"] == "screen" and layer["opacity"] == 40
    assert layer["overlay"]["source"] == "gradient"
    assert timeline.validate_timeline(out)["ok"]


def test_keyframes_evaluate_and_drive_opacity(job):
    tl = timeline.build_timeline(job)
    layer = timeline.get_layer(tl, "source")
    layer["keyframes"] = [
        {"frame": 0, "property": "opacity", "value": 0,
         "easing": "linear"},
        {"frame": 4, "property": "opacity", "value": 100,
         "easing": "linear"}]
    assert timeline.evaluate_keyframes(layer, 2)["opacity"] == 50
    assert timeline.evaluate_keyframes(layer, 5)["opacity"] == 100
    # Relight off: frame 0 source is invisible (black canvas),
    # frame 4 fully visible.
    tl = timeline.delete_layer(tl, "relight")
    dark = timeline.render_timeline_frame(tl, 0)
    bright = timeline.render_timeline_frame(tl, 4)
    assert float(dark.mean()) == pytest.approx(0.0, abs=1e-6)
    assert float(bright.mean()) > 0.3


# ---- blend modes -------------------------------------------------
@pytest.mark.parametrize("mode,expected", [
    ("normal", 0.25), ("multiply", 0.125), ("screen", 0.625),
    ("overlay", 0.25), ("add", 0.75), ("linear_dodge", 0.75),
    ("subtract", 0.25), ("divide", 1.0), ("soft_light", 0.375),
    ("hard_light", 0.25), ("color_dodge", 2 / 3),
    ("color_burn", 0.0), ("darken", 0.25), ("lighten", 0.5),
    ("difference", 0.25),
])
def test_blend_modes_numeric(mode, expected):
    base = np.full((2, 2, 3), 0.5, np.float32)
    top = np.full((2, 2, 3), 0.25, np.float32)
    out = timeline.blend_frame(base, top, mode, 100)
    assert float(out[0, 0, 0]) == pytest.approx(expected, abs=1e-5)
    # Half opacity mixes halfway back to base.
    half = timeline.blend_frame(base, top, mode, 50)
    assert float(half[0, 0, 0]) == pytest.approx(
        0.5 * 0.5 + 0.5 * expected, abs=1e-5)


def test_blend_alpha_and_errors():
    base = np.full((2, 2, 3), 0.0, np.float32)
    top = np.ones((2, 2, 4), np.float32)
    top[..., 3] = 0.5
    out = timeline.blend_frame(base, top, "normal", 100)
    assert float(out[0, 0, 0]) == pytest.approx(0.5)
    with pytest.raises(ValueError, match="blend mode"):
        timeline.blend_frame(base, top, "vivid", 100)
    with pytest.raises(ValueError, match="opacity"):
        timeline.blend_frame(base, top, "normal", 101)
    with pytest.raises(ValueError, match="shape mismatch"):
        timeline.blend_frame(base, np.zeros((3, 3, 3), np.float32))


# ---- validation / traversal --------------------------------------
def test_validate_refuses_traversal_and_bad_values(job):
    tl = timeline.build_timeline(job)
    timeline.get_layer(tl, "source")["media"] = "../outside.png"
    report = timeline.validate_timeline(tl)
    assert not report["ok"]
    assert any("escapes the job folder" in e
               for e in report["errors"])
    with pytest.raises(ValueError, match="escapes"):
        timeline.save_timeline(tl, os.path.join(job, "tl.json"))

    tl = timeline.build_timeline(job)
    layer = timeline.get_layer(tl, "relight")
    layer["blend"] = "vivid"
    layer["opacity"] = 140
    tl["layers"].append(dict(layer))  # duplicate id
    report = timeline.validate_timeline(tl)
    assert not report["ok"]
    assert any("blend" in e for e in report["errors"])
    assert any("opacity" in e for e in report["errors"])
    assert any("duplicate" in e for e in report["errors"])


def test_save_load_roundtrip(job, tmp_path):
    tl = timeline.build_timeline(job)
    path = str(tmp_path / "tl.json")
    timeline.save_timeline(tl, path)
    assert timeline.load_timeline(path) == tl


# ---- compositing / rendering -------------------------------------
def test_composite_layers_effects_overlay(job):
    tl = timeline.build_timeline(job)
    tl = timeline.delete_layer(tl, "relight")
    tl = timeline.add_overlay(tl, {
        "id": "wash", "source": "solid", "color": "#ff0000",
        "blend": "multiply", "opacity": 100})
    tl = timeline.add_layer(tl, timeline.new_layer(
        "grade", "Grade", "effect", 6,
        effects=[{"type": "saturation",
                  "params": {"value": 0.0}}]))
    notes = []
    out = timeline.composite_timeline(
        tl, 0,
        layer_images={"source": np.full((16, 20, 3), 0.5,
                                        np.float32)},
        notes=notes)
    # Multiply by red, then desaturate: grey at red's mean.
    assert out.shape == (16, 20, 3)
    assert np.allclose(out[..., 0], out[..., 1], atol=1e-4)
    assert float(out.mean()) == pytest.approx(0.5 / 3, abs=0.02)


def test_render_honours_split_segment_settings(job, tmp_path):
    tl = timeline.build_timeline(job)
    tl = timeline.split_layer(tl, "relight", 3)  # the scene cut
    timeline.get_layer(tl, "relight-b")["relight_settings"][
        "exposure"] = 0.05
    before = timeline.render_timeline_frame(tl, 2)
    after = timeline.render_timeline_frame(tl, 3)
    assert float(after.mean()) < float(before.mean()) * 0.6
    report = timeline.render_timeline(tl, str(tmp_path / "out"))
    assert report["frames"] == 6
    assert all(os.path.isfile(f) for f in report["files"])
    with pytest.raises(ValueError, match="inside the job"):
        timeline.render_timeline(tl, os.path.join(job, "relit2"))


def test_render_in_frame_offset(job):
    tl = timeline.build_timeline(job)
    tl = timeline.delete_layer(tl, "relight")
    tl = timeline.trim_layer(tl, "source", in_frame=3,
                             duration_frames=3)
    out = timeline.render_timeline_frame(tl, 0)
    # Source frame 3 has red 0.4 + 3*0.03.
    assert float(out[..., 0].mean()) == pytest.approx(0.49,
                                                      abs=0.01)


# ---- overlays in the relight engine ------------------------------
def test_relight_overlay_blend_and_roundtrip():
    settings = relight.RelightSettings.from_dict({"overlays": [
        {"id": "wash", "source": "solid", "color": "#ff0000",
         "blend": "multiply", "opacity": 100}]})
    assert settings.to_dict()["overlays"][0]["blend"] == "multiply"
    img = np.full((8, 8, 3), 0.5, np.float32)
    plain = relight.relight_frame(img, {}, relight.RelightSettings())
    washed = relight.relight_frame(img, {}, settings)
    assert float(washed[..., 1].mean()) == pytest.approx(0.0,
                                                         abs=1e-5)
    assert float(washed[..., 0].mean()) == pytest.approx(
        float(plain[..., 0].mean()), abs=1e-5)


def test_relight_overlay_cleaning_and_unreadable_named():
    settings = relight.RelightSettings.from_dict({"overlays": [
        {"source": "bogus", "blend": "nope", "opacity": 999,
         "scale": 100}]})
    overlay = settings.overlays[0]
    assert overlay["source"] == "solid"
    assert overlay["blend"] == "normal"
    assert overlay["opacity"] == 100
    assert overlay["scale"] == 8.0
    assert len(settings.adjustments) >= 4

    settings = relight.RelightSettings.from_dict({"overlays": [
        {"id": "logo", "source": "image",
         "path": "/nonexistent/logo.png"}]})
    _out, components = relight.relight_frame(
        np.full((8, 8, 3), 0.5, np.float32), {}, settings,
        return_components=True)
    assert any("logo" in note and "unreadable" in note
               for note in components["derived"])


def test_relight_no_overlays_byte_identical():
    img = np.random.default_rng(1).random((12, 12, 3),
                                          dtype=np.float32)
    a = relight.relight_frame(img, {}, relight.RelightSettings())
    b = relight.relight_frame(
        img, {}, relight.RelightSettings.from_dict(
            {"overlays": []}))
    assert np.array_equal(a, b)


def test_overlay_gradient_image_transform(tmp_path):
    gradient = timeline.render_overlay(
        {"source": "gradient", "color": "#000000",
         "color2": "#ffffff", "angle": 0}, (10, 20))
    assert gradient.shape == (10, 20, 4)
    assert float(gradient[:, 0, 0].mean()) < \
        float(gradient[:, -1, 0].mean())
    logo = tmp_path / "logo.png"
    io_utils.save_png(str(logo),
                      np.full((4, 4, 3), 1.0, np.float32))
    placed = timeline.render_overlay(
        {"source": "image", "path": str(logo), "x": 0.25,
         "y": 0.5, "scale": 0.5, "rotation": 30}, (20, 20))
    assert placed.shape == (20, 20, 4)
    assert float(placed[..., 3].max()) > 0.9
    assert float(placed[:, -1, 3].max()) == pytest.approx(0.0,
                                                          abs=0.01)


def test_post_effect_types_match_relight_chain():
    fields = {f for group in relight._POST_STAGE_FIELDS.values()
              for f in group}
    assert set(timeline.POST_EFFECT_TYPES) == fields


# ---- library -----------------------------------------------------
def test_library_roundtrip(job, user_dir):
    tl = timeline.build_timeline(job, name="My Edit")
    metadata = timeline_library.save_timeline(tl)
    assert metadata["id"] == "My-Edit"
    assert metadata["frames"] == 6 and metadata["fps"] == 24.0
    assert metadata["layer_count"] == len(tl["layers"])
    assert metadata["job_dir"] == tl["job_dir"]
    assert metadata["saved_at"]
    assert os.path.isfile(os.path.join(
        str(user_dir), "timelines", "My-Edit.json"))

    listing = timeline_library.list_timelines()
    assert [m["id"] for m in listing["timelines"]] == ["My-Edit"]
    assert listing["errors"] == []
    loaded = timeline_library.load_timeline("My-Edit")
    assert loaded["timeline"] == tl
    assert loaded["metadata"]["name"] == "My Edit"

    # Same name + same job updates in place.
    tl2 = timeline.split_layer(tl, "relight", 3)
    timeline_library.save_timeline(tl2)
    assert len(timeline_library.list_timelines()
               ["timelines"]) == 1
    assert timeline_library.load_timeline(
        "My-Edit")["metadata"]["layer_count"] == \
        len(tl["layers"]) + 1

    deleted = timeline_library.delete_timeline("My-Edit")
    assert deleted["id"] == "My-Edit"
    assert timeline_library.list_timelines()["timelines"] == []
    with pytest.raises(ValueError, match="no saved timeline"):
        timeline_library.load_timeline("My-Edit")
    with pytest.raises(ValueError, match="bad timeline id"):
        timeline_library.load_timeline("../escape")


def test_library_corrupt_named_not_fatal(job, user_dir):
    tl = timeline.build_timeline(job, name="Good")
    timeline_library.save_timeline(tl)
    folder = user_dir / "timelines"
    (folder / "broken.json").write_text("{not json")
    listing = timeline_library.list_timelines()
    assert [m["id"] for m in listing["timelines"]] == ["Good"]
    assert listing["errors"][0]["file"] == "broken.json"
    assert "corrupt" in listing["errors"][0]["error"]


# ---- desktop API + CLI -------------------------------------------
def test_desktop_api_routes(job, user_dir):
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/build", {"job_dir": job})
    assert code == 200
    tl = payload["timeline"]
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/validate", {"timeline": tl})
    assert code == 200 and payload["ok"]
    code, payload = desktop_api.handle(
        "POST", "/api/timelines/save",
        {"timeline": tl, "name": "API Edit"})
    assert code == 200 and payload["saved"]["id"] == "API-Edit"
    code, payload = desktop_api.handle("GET", "/api/timelines")
    assert code == 200
    assert [m["id"] for m in payload["timelines"]] == ["API-Edit"]
    code, payload = desktop_api.handle(
        "GET", "/api/timelines/API-Edit")
    assert code == 200 and payload["timeline"]["frames"] == 6
    code, payload = desktop_api.handle(
        "GET", "/api/timelines?id=API-Edit")
    assert code == 200
    code, _payload = desktop_api.handle(
        "GET", "/api/timelines/nope")
    assert code == 404
    code, payload = desktop_api.handle(
        "POST", "/api/timelines/delete", {"id": "API-Edit"})
    assert code == 200 and payload["timelines"] == []
    code, payload = desktop_api.handle(
        "POST", "/api/timeline/build", {})
    assert code == 400 and "job_dir" in payload["error"]


def test_cli_build_validate_render(job, tmp_path, capsys):
    from amvfx.cli import main
    tl_path = str(tmp_path / "tl.json")
    assert main(["timeline", "build", job, "-o", tl_path]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["frames"] == 6 and "relight" in out["layers"]
    assert main(["timeline", "validate", tl_path]) == 0
    capsys.readouterr()
    assert main(["timeline", "render", tl_path, "-o",
                 str(tmp_path / "seq")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == 6
    assert os.path.isfile(os.path.join(str(tmp_path / "seq"),
                                       "frame_0006.png"))
