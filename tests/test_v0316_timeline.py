"""v0.321.0 Timeline AE/CapCut: media bin, blend/unmult/key,
transform, split/trim/duplicate, live composite.

Pins: bin probe/add (image/video/audio), external media layers
validate (the old From-clip overlay escaped the job folder and
failed validation), all blend modes, unmult alpha recovery,
chroma + AI-alpha keying, transform placement without squeeze,
audio lane silent-note, renderer bin/drag/trim/inspector wiring.
"""
import os

import numpy as np
import pytest

from amvfx import io_utils, timeline as tl_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def base_tl(layers, width=20, height=10, frames=10):
    return {"kind": "amvfx-timeline", "schema": 1, "frames": frames,
            "fps": 24, "width": width, "height": height,
            "job_dir": "/nonexistent-job", "layers": layers}


def layer(**kw):
    out = {"id": "l1", "name": "L1", "kind": "media",
           "media": "/tmp/x.png", "media_kind": "image",
           "start_frame": 0, "in_frame": 0, "duration_frames": 10,
           "enabled": True, "guide": False, "blend": "normal",
           "opacity": 100, "effects": [], "keyframes": []}
    out.update(kw)
    return out


def test_unmult_recovers_alpha_black_and_white():
    glow = np.zeros((6, 6, 3), np.float32)
    glow[3, 3] = [1.0, 0.5, 0.0]
    out = tl_mod.unmult_frame(glow)
    assert out[3, 3, 3] == pytest.approx(1.0)
    assert out[3, 3, :3] == pytest.approx([1.0, 0.5, 0.0])
    assert out[0, 0, 3] == 0.0
    white = np.ones((6, 6, 3), np.float32)
    white[3, 3] = [0.0, 0.5, 1.0]
    out = tl_mod.unmult_frame(white, color="#ffffff")
    assert out[3, 3, 3] == pytest.approx(1.0)
    assert out[0, 0, 3] == 0.0


def test_chroma_and_ai_alpha_keying():
    img = np.zeros((10, 10, 3), np.float32)
    img[:] = [0, 1, 0]
    img[4:6, 4:6] = [1, 0, 0]
    keyed = tl_mod.apply_layer_key(
        img, {"id": "x", "key": {"mode": "chroma"}})
    assert keyed[0, 0, 3] < 0.05          # screen gone
    assert keyed[5, 5, 3] > 0.95          # subject stays
    matte = np.zeros((10, 10), np.float32)
    matte[4:6, 4:6] = 1.0
    ai = tl_mod.apply_layer_key(
        img, {"id": "x", "key": {"mode": "ai_alpha"}},
        alpha_matte=matte)
    assert ai[0, 0, 3] == 0.0 and ai[5, 5, 3] == 1.0
    # alpha_fn (model) path + honest unavailable note
    ai2 = tl_mod.apply_layer_key(
        img, {"id": "x", "key": {"mode": "ai_alpha"}},
        alpha_fn=lambda rgb: matte)
    assert ai2[5, 5, 3] == 1.0
    notes = []
    unkeyed = tl_mod.apply_layer_key(
        img, {"id": "x", "key": {"mode": "ai_alpha"}},
        notes=notes)
    assert unkeyed.shape[2] == 3
    assert any("alpha model" in n for n in notes)


def test_transform_places_without_squeeze():
    img = np.zeros((10, 10, 4), np.float32)
    img[..., 0] = 1.0
    img[..., 3] = 1.0
    out = tl_mod.transform_frame(
        img, {"x": 0.25, "scale": 0.5}, (10, 20))
    assert out.shape == (10, 20, 4)
    # contain-fit 10px wide * 0.5 = 5px, centred at 15 -> 13..17
    assert out[5, 15, 3] > 0.9
    assert out[5, 2, 3] < 0.1
    ident = tl_mod.transform_frame(img, None, (10, 10))
    assert np.array_equal(ident, img)


def test_media_bin_probe_add_and_external_validation(tmp_path):
    png = tmp_path / "plate.png"
    io_utils.save_png(str(png), np.full((8, 16, 3), 0.5,
                                        np.float32))
    entry = tl_mod.probe_media(str(png))
    assert entry["kind"] == "image" and entry["width"] == 16
    tl = base_tl([])
    tl, entry = tl_mod.add_media_to_bin(tl, entry)
    tl, again = tl_mod.add_media_to_bin(tl, entry)
    assert len(tl["media_bin"]) == 1 and again["id"] == entry["id"]
    tl, lid = tl_mod.add_media_layer(tl, entry, start_frame=2)
    assert tl["layers"][-1]["kind"] == "media"
    report = tl_mod.validate_timeline(tl)
    assert report["ok"], report
    frame = tl_mod.render_timeline_frame(tl, 2)
    assert frame.shape == (10, 20, 3)
    with pytest.raises(ValueError, match="not video"):
        tl_mod.probe_media(str(tmp_path / "x.txt"))


def test_composite_blend_unmult_transform_audio_note():
    glow = np.zeros((10, 20, 3), np.float32)
    glow[5, 10] = [1.0, 0.5, 0.0]
    tl = base_tl([
        layer(id="bg", kind="overlay", media=None,
              overlay={"source": "solid", "color": "#0000ff"}),
        layer(id="fg", blend="screen",
              transform={"x": 0.25, "scale": 0.5},
              unmult={"enabled": True}),
        layer(id="au", kind="audio", media="/tmp/a.mp3",
              media_kind="audio"),
    ])
    assert tl_mod.validate_timeline(tl)["ok"]
    notes = []
    out = tl_mod.composite_timeline(
        tl, 0, layer_images={"fg": glow}, notes=notes)
    assert out[5, 15] == pytest.approx([1.0, 0.5, 1.0], abs=0.05)
    assert out[0, 0] == pytest.approx([0, 0, 1], abs=0.01)
    assert any("audio layer" in n for n in notes)
    for mode in tl_mod.BLEND_MODES:
        blended = tl_mod.blend_frame(
            np.full((4, 4, 3), 0.4, np.float32),
            np.full((4, 4, 3), 0.6, np.float32), mode, 80)
        assert blended.shape == (4, 4, 3)


def test_split_trim_duplicate_keep_payloads():
    tl = base_tl([layer(key={"mode": "chroma"},
                        transform={"scale": 0.5},
                        unmult={"enabled": True})])
    split = tl_mod.split_layer(tl, "l1", 4)
    assert [l["duration_frames"] for l in split["layers"]] == [4, 6]
    assert split["layers"][1]["in_frame"] == 4
    assert split["layers"][1]["key"]["mode"] == "chroma"
    dup = tl_mod.duplicate_layer(tl, "l1")
    assert dup["layers"][1]["transform"]["scale"] == 0.5
    trimmed = tl_mod.trim_layer(tl, "l1", start_frame=2)
    assert trimmed["layers"][0]["in_frame"] == 2
    assert trimmed["layers"][0]["duration_frames"] == 8


def test_renderer_timeline_wiring():
    app = read("desktop", "renderer", "app.js")
    for pin in ("media-bin", "importMediaToBin",
                "addBinEntryToTimeline", "data-trim",
                "layer-key-mode", "layer-unmult:strength",
                "layer-tx:scale", "BLEND_MODES",
                "/api/timeline/media/probe", "text/amvfx-media",
                "AI green-screen", "data-layer-waveform",
                "pickFiles"):
        assert pin in app, pin
    css = read("desktop", "renderer", "styles.css")
    assert ".media-bin" in css and ".trim-handle" in css
    api = read("amvfx", "desktop_api.py")
    assert "/api/timeline/media/probe" in api
