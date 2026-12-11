"""v0.59.0: tilt-shift miniature look field + Miniature Diorama
built-in, Element 3D extrude plugin preset, .cube BOM bug fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _stripes():
    # Horizontal stripes: blur mixes neighbouring rows, so blurred
    # rows move toward mid-grey while the sharp band keeps contrast.
    img = np.zeros((96, 32, 3), dtype=np.float32)
    img[::2] = 1.0
    return img


def test_tiltshift_blurs_edges_keeps_centre_band():
    img = _stripes()
    out = looks.apply_look(img, looks.Look("T", tiltshift=1.0))
    # Centre band rows keep their stripe contrast.
    assert out[48, 0, 0] == pytest.approx(img[48, 0, 0], abs=0.05)
    assert out[49, 0, 0] == pytest.approx(img[49, 0, 0], abs=0.05)
    # Top/bottom rows are blurred toward mid-grey.
    assert 0.25 < out[0, 0, 0] < 0.75
    assert 0.25 < out[95, 0, 0] < 0.75
    flat = np.full((32, 32, 3), 0.4, dtype=np.float32)
    assert np.allclose(
        looks.apply_look(flat, looks.Look("T", tiltshift=1.0)), flat,
        atol=1e-5)


def test_miniature_diorama_builtin_and_old_custom_look_loads():
    assert "Miniature Diorama" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Miniature Diorama")
    assert look.tiltshift > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "diffusion": 0.3})
    assert old.tiltshift == 0.0 and old.diffusion == 0.3
    assert looks.Look("T", tiltshift=9).validated().tiltshift == 1.0


def test_tiltshift_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", tiltshift=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_element_3d_unlocks_extrude():
    effects = [{"displayName": "Element",
                "matchName": "VideoCopilotElement3D",
                "category": "Video Copilot", "version": "2.2"}]
    det = ae_plugins.detect(effects)
    assert det["element-3d"]["detected"]
    avail = ae_plugins.preset_availability(det)["extrude-3d"]
    assert avail["available"] and avail["via"] == ["element-3d"]
    stack = ae_plugins.effect_stack("extrude-3d", det)
    assert stack["match_name"] == "VideoCopilotElement3D"


def test_extrude_locked_names_element_3d():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)["extrude-3d"]
    assert not avail["available"]
    assert "Element 3D" in avail["needs_message"]
    with pytest.raises(ValueError, match="Element 3D"):
        ae_plugins.effect_stack("extrude-3d", det)


def test_cube_with_utf8_bom_reads(tmp_path):
    # Windows editors save .cube files with a BOM; it used to glue
    # itself to TITLE and fail the whole file as a bad row.
    rows = "\n".join("0 0 0" for _ in range(8))
    bom = tmp_path / "bom.cube"
    bom.write_bytes(b"\xef\xbb\xbf" +
                    f'TITLE "x"\nLUT_3D_SIZE 2\n{rows}\n'.encode())
    assert looks.read_cube(bom).shape == (2, 2, 2, 3)
    plain = tmp_path / "plain.cube"
    plain.write_text(f'TITLE "x"\nLUT_3D_SIZE 2\n{rows}\n')
    assert looks.read_cube(plain).shape == (2, 2, 2, 3)
