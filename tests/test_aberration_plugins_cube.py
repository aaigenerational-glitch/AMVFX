"""v0.56.0: chromatic-aberration look field + Prism Edge built-in,
Twixtor/RSMB plugin detection with slow-mo/motion-blur presets, and
the .cube LUT_3D_INPUT_RANGE silent-colour-shift bug fix."""
import numpy as np
import pytest

from amvfx import ae_plugins, looks


def _img():
    img = np.zeros((64, 64, 3), np.float32)
    img[:, 48:] = 1.0          # hard vertical edge off-centre
    return img


def test_aberration_fringes_edges_not_centre_or_flat():
    out = looks.apply_look(_img(), looks.Look(aberration=1.0))
    # Near the right edge the red/blue samples split around the edge:
    # channels no longer agree somewhere off-centre.
    assert np.abs(out[..., 0] - out[..., 2]).max() > 0.1
    # A flat image has nothing to fringe — unchanged everywhere.
    flat = np.full((32, 32, 3), 0.5, np.float32)
    assert np.allclose(looks.apply_look(flat, looks.Look(aberration=1.0)),
                       flat, atol=1e-6)
    # Centre column: radial offset is ~0, so no fringing there.
    centre = looks.apply_look(_img(), looks.Look(aberration=1.0))[:, 30:34]
    assert np.abs(centre[..., 0] - centre[..., 2]).max() < 0.35


def test_aberration_validated_and_old_looks_load():
    look = looks.Look.from_dict({"name": "X", "aberration": 7})
    assert look.aberration == 1.0               # clamped
    assert look.to_dict()["aberration"] == 1.0
    with pytest.raises(ValueError):
        looks.Look(aberration=float("nan")).validated()
    # Old custom looks (pre-aberration) still load, defaulting to 0.
    assert looks.Look.from_dict({"name": "Old", "glow": 0.5}).aberration == 0


def test_prism_edge_builtin_and_lut_strips_aberration():
    look = looks.builtin_look("prism edge")
    assert look.aberration > 0 and looks.has_spatial(look)
    lut = looks.make_lut(look, size=9)
    plain = looks.make_lut(
        looks.Look.from_dict({**look.to_dict(), "glow": 0,
                              "aberration": 0}), size=9)
    assert np.allclose(lut, plain)  # spatial fields never enter a LUT


def test_desktop_and_cep_surfaces_carry_aberration():
    app = open("desktop/renderer/app.js", encoding="utf-8").read()
    assert '"aberration"' in app  # desktop custom-look slider
    cep = open("AE/cep-extension/client/index.html",
               encoding="utf-8").read()
    assert "Prism Edge" in cep     # CEP finishing-look picker
    assert "Twixtor" in cep and "RSMB" in cep


def _fx(display, match):
    return {"displayName": display, "matchName": match,
            "category": "", "version": ""}


def test_twixtor_and_rsmb_unlock_presets():
    det = ae_plugins.detect([
        _fx("Twixtor", "REVisionEffects Twixtor"),
        _fx("RSMB", "REVisionEffects RSMB"),
    ])
    assert det["twixtor"]["detected"] and det["rsmb"]["detected"]
    avail = ae_plugins.preset_availability(det)
    assert avail["smooth-slowmo"]["available"]
    # RSMB joins slow-mo as the motion-blur companion step.
    roles = [s["role"] for s in avail["smooth-slowmo"]["steps"]]
    assert roles == ["primary", "motion-blur finish"]
    assert avail["motion-blur"]["available"]
    stack = ae_plugins.effect_stack("motion-blur", det)
    assert stack["plugin"] == "rsmb"


def test_slowmo_locked_message_names_twixtor():
    det = ae_plugins.detect([])
    avail = ae_plugins.preset_availability(det)
    assert not avail["smooth-slowmo"]["available"]
    assert "Twixtor (RE:Vision Effects)" in \
        avail["smooth-slowmo"]["needs_message"]
    assert "ReelSmart Motion Blur (RSMB)" in \
        avail["motion-blur"]["needs_message"]
    with pytest.raises(ValueError, match="Twixtor"):
        ae_plugins.effect_stack("smooth-slowmo", det)


def test_cube_input_range_non_default_refused(tmp_path):
    lut = looks.make_lut(looks.builtin_look("Neutral"), size=2)
    path = tmp_path / "x.cube"
    looks.write_cube(path, lut)
    text = path.read_text(encoding="utf-8")
    # Default range is fine.
    path.write_text(text.replace(
        'LUT_3D_SIZE 2', 'LUT_3D_SIZE 2\nLUT_3D_INPUT_RANGE 0 1'),
        encoding="utf-8")
    assert looks.read_cube(path).shape == (2, 2, 2, 3)
    # A rescaled input range must not be silently ignored (it would
    # shift every colour, the same trap as a non-default DOMAIN).
    path.write_text(text.replace(
        'LUT_3D_SIZE 2', 'LUT_3D_SIZE 2\nLUT_3D_INPUT_RANGE 0 4'),
        encoding="utf-8")
    with pytest.raises(ValueError, match="input range"):
        looks.read_cube(path)
