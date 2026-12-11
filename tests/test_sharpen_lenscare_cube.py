"""v0.57.0: unsharp-mask sharpen look field + Crisp Lines built-in,
Frischluft Lenscare detection with the depth-blur preset, and the
.cube duplicate-LUT_3D_SIZE silent-reinterpretation bug fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _img():
    img = np.full((64, 64, 3), 0.3, np.float32)
    img[:, 32:] = 0.7          # one hard vertical edge
    return img


def test_sharpen_overshoots_edges_not_flat():
    out = looks.apply_look(_img(), looks.Look(sharpen=1.0))
    # Unsharp mask overshoots on both sides of the edge...
    assert out[32, 31, 0] < 0.3 and out[32, 32, 0] > 0.7
    # ...and leaves flat areas (far from the edge) untouched.
    assert np.allclose(out[:, :20], 0.3, atol=1e-6)
    flat = np.full((32, 32, 3), 0.5, np.float32)
    assert np.allclose(looks.apply_look(flat, looks.Look(sharpen=1.0)),
                       flat, atol=1e-6)


def test_sharpen_validated_and_old_looks_load():
    look = looks.Look.from_dict({"name": "X", "sharpen": 7})
    assert look.sharpen == 1.0                  # clamped
    assert look.to_dict()["sharpen"] == 1.0
    with pytest.raises(ValueError):
        looks.Look(sharpen=float("nan")).validated()
    # Old custom looks (pre-sharpen) still load, defaulting to 0.
    assert looks.Look.from_dict({"name": "Old", "glow": 0.5}).sharpen == 0


def test_crisp_lines_builtin_and_lut_strips_sharpen():
    look = looks.builtin_look("crisp lines")
    assert look.sharpen > 0 and looks.has_spatial(look)
    lut = looks.make_lut(look, size=9)
    plain = looks.make_lut(
        looks.Look.from_dict({**look.to_dict(), "sharpen": 0}), size=9)
    assert np.allclose(lut, plain)  # spatial fields never enter a LUT


def test_desktop_and_cep_surfaces_carry_sharpen():
    app = open("desktop/renderer/app.js", encoding="utf-8").read()
    assert '"sharpen"' in app      # desktop custom-look slider
    cep = open("AE/cep-extension/client/index.html",
               encoding="utf-8").read()
    assert "Crisp Lines" in cep    # CEP finishing-look picker
    assert "Lenscare" in cep


def _fx(display, match):
    return {"displayName": display, "matchName": match,
            "category": "Frischluft", "version": "1"}


def test_lenscare_detection_unlocks_depth_blur():
    det = ae_plugins.detect(
        [_fx("FL Depth of Field", "Frischluft FL Depth of Field")])
    assert det["lenscare"]["detected"]
    avail = ae_plugins.preset_availability(det)
    assert avail["depth-blur"]["available"]
    stack = ae_plugins.effect_stack("depth-blur", det)
    assert stack["plugin"] == "lenscare"
    assert stack["steps"][0]["match_name"] == \
        "Frischluft FL Depth of Field"
    # Locked without it, naming the exact plugin needed.
    locked = ae_plugins.preset_availability(ae_plugins.detect([]))
    assert not locked["depth-blur"]["available"]
    assert "Lenscare" in locked["depth-blur"]["needs_message"]
    with pytest.raises(ValueError, match="Lenscare"):
        ae_plugins.effect_stack("depth-blur", ae_plugins.detect([]))


def test_cube_duplicate_size_refused(tmp_path):
    path = tmp_path / "dup.cube"
    rows = "\n".join("0 0 0" for _ in range(8))
    path.write_text(f"LUT_3D_SIZE 2\n{rows}\nLUT_3D_SIZE 2\n",
                    encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate LUT_3D_SIZE"):
        looks.read_cube(str(path))
