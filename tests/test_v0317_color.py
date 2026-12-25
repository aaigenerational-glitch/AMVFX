"""v0.318.0 Color interactive controls: Levels arrows, Curves
RGB/R/G/B points, LUT folder auto-sync + applied previews,
wheels/qualifier/vignette-pad audit of the 62 tools, fast live
preview (384px coalesced + cache, scopes latency fix)."""
import os

import numpy as np
import pytest

from amvfx import effects, io_utils, lut_library

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def cube_text(size=2, swap=False):
    lines = ['TITLE "Test LUT"', f"LUT_3D_SIZE {size}"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                vals = [r / (size - 1), g / (size - 1),
                        b / (size - 1)]
                if swap:
                    vals = [vals[2], vals[1], vals[0]]
                lines.append(" ".join(str(v) for v in vals))
    return "\n".join(lines) + "\n"


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_lut_folder_sync_import_get_preview(user_dir, tmp_path):
    lib = lut_library.list_luts()
    assert lib["count"] == 0
    assert lib["dir"].endswith(os.path.join(".amvfx", "luts")) or \
        lib["dir"].endswith("luts")
    # Drop a file in the folder: auto-sync sees it, signature moves.
    with open(os.path.join(lib["dir"], "warm.cube"), "w") as f:
        f.write(cube_text(swap=True))
    with open(os.path.join(lib["dir"], "bad.cube"), "w") as f:
        f.write("LUT_1D_SIZE 16\n0 0 0\n")
    lib2 = lut_library.list_luts()
    assert lib2["count"] == 2
    assert lib2["signature"] != lib["signature"]
    by_name = {e["name"]: e for e in lib2["luts"]}
    assert by_name["warm"]["size"] == 2
    assert by_name["warm"]["title"] == "Test LUT"
    assert "1D" in by_name["bad"]["error"]
    lut = lut_library.load_lut("warm.cube")
    assert lut["size"] == 2 and len(lut["data"]) == 24
    with pytest.raises(ValueError):
        lut_library.load_lut("../warm.cube")
    # Find-LUT import copies + validates; duplicate content is
    # recognised, a different LUT with same name is suffixed.
    src = tmp_path / "cool.cube"
    src.write_text(cube_text())
    out = lut_library.import_lut(str(src))
    assert out["file"] == "cool.cube" and out["copied"]
    src.write_text(cube_text(swap=True))
    out2 = lut_library.import_lut(str(src))
    assert out2["file"] == "cool (2).cube"
    with pytest.raises(ValueError):
        lut_library.import_lut(str(tmp_path / "nope.png"))
    # Applied-frame previews: valid LUTs get thumbs, bad named.
    img = np.zeros((36, 64, 3), np.float32)
    img[..., 0] = 0.9
    prev = lut_library.preview_thumbs(
        img, str(tmp_path / "previews"))
    assert "warm.cube" in prev["thumbs"]
    assert os.path.isfile(prev["thumbs"]["warm.cube"])
    thumb = io_utils.load_image(prev["thumbs"]["warm.cube"])
    # R/B swap: red frame becomes blue-dominant.
    assert thumb[..., 2].mean() > thumb[..., 0].mean()
    assert "bad.cube" in prev["errors"]


def test_luts_api_route(user_dir, tmp_path):
    from amvfx.desktop_api import handle
    code, body = handle("POST", "/api/luts", {"action": "list"})
    assert code == 200 and body["count"] == 0
    src = tmp_path / "x.cube"
    src.write_text(cube_text())
    code, body = handle("POST", "/api/luts",
                        {"action": "import", "path": str(src)})
    assert code == 200 and body["count"] == 1
    code, body = handle("POST", "/api/luts",
                        {"action": "get", "file": "x.cube"})
    assert code == 200 and body["lut"]["size"] == 2
    img = tmp_path / "frame.png"
    io_utils.save_png(str(img), np.full((36, 64, 3), 0.5, np.float32))
    code, body = handle("POST", "/api/luts",
                        {"action": "previews", "image": str(img)})
    assert code == 200 and "x.cube" in body["thumbs"]
    code, body = handle("POST", "/api/luts", {"action": "nope"})
    assert code == 400


def test_scopes_shapes_kept_and_fast_enough():
    img = np.random.default_rng(3).random((270, 480, 3)) \
        .astype(np.float32)
    s = effects.scopes(img)
    assert len(s["histogram"]) == 3
    assert all(len(h) == 64 for h in s["histogram"])
    assert len(s["waveform"]) == 64
    assert len(s["vectorscope"]) == 64
    assert s["clipping"]["sampled_pixels"] <= 192 * 108 + 512


def test_registry_audit_62_proper_controls():
    reg = effects.registry()
    assert len(reg) == 62
    app = read("desktop", "renderer", "app.js")
    # Specialised controls exist for the tools sliders cannot serve.
    for marker in ("data-levels-arrow", "data-curve-point",
                   "CURVE_CHANNELS", "data-wheel", "data-hue-window",
                   "data-xy-pad", "lut-find", "lut-open-folder",
                   "Find LUT", "Open LUT Folder",
                   "refreshColorPreview(true)",
                   "colorPreviewCache", "fast 384px"):
        assert marker in app, marker
    # Points params are never dumped as a text box any more.
    assert 'if (spec.type === "points") return "";' in app
    assert "spec.integer ? 1 : 0.01" in app
    main = read("desktop", "main.js")
    assert 'kind === "lut"' in main and '"cube"' in main
    css = read("desktop", "renderer", "styles.css")
    assert ".curve-svg" in css and "aspect-ratio:1/1" in css
    assert ".wheel{" in css and ".hue-bar" in css


def test_version_pin():
    assert read("VERSION").strip() == "0.318.0"
