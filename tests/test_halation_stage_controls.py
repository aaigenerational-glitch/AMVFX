"""v0.55.0: halation look field + Retro Halation built-in, Character
Stage shadow/rim controls on desktop + CEP surfaces."""
import pathlib

import numpy as np
import pytest

from amvfx import looks

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _img():
    img = np.zeros((64, 64, 3), np.float32)
    img[28:36, 28:36] = 1.0  # bright core on black
    return img


def test_halation_halos_red_around_highlights_only():
    out = looks.apply_look(_img(), looks.Look(halation=1.0))
    halo = out[28, 20]          # beside the bright core
    far = out[2, 2]
    assert halo[0] > halo[1] > halo[2] > 0  # red-orange falloff
    assert far.max() < halo[0] * 0.5        # halo stays local
    dark = looks.apply_look(np.zeros((16, 16, 3), np.float32),
                            looks.Look(halation=1.0))
    assert dark.max() == 0                   # nothing bright, no halo


def test_halation_validated_and_round_trips():
    look = looks.Look.from_dict({"name": "X", "halation": 7})
    assert look.halation == 1.0              # clamped
    assert look.to_dict()["halation"] == 1.0
    with pytest.raises(ValueError):
        looks.Look(halation=float("nan")).validated()
    # Old custom looks (pre-halation) still load, defaulting to 0.
    assert looks.Look.from_dict({"name": "Old", "glow": 0.5}).halation == 0


def test_retro_halation_builtin_and_lut_strips_halation():
    look = looks.builtin_look("retro halation")
    assert look.halation > 0 and looks.has_spatial(look)
    lut = looks.make_lut(look, size=9)
    plain = looks.make_lut(
        looks.Look(**{**look.to_dict(), "glow": 0, "grain": 0,
                      "halation": 0}), size=9)
    assert np.allclose(lut, plain)  # spatial fields never enter a LUT


def test_stage_shadow_rim_controls_wired():
    html = (ROOT / "desktop/renderer/index.html").read_text()
    app = (ROOT / "desktop/renderer/app.js").read_text()
    for field in ("stage-shadow-opacity", "stage-shadow-softness",
                  "stage-rim"):
        assert field in html and field in app
    for key in ("shadow_opacity", "shadow_softness", "rim_strength"):
        assert key in app
    cep_html = (ROOT / "AE/cep-extension/client/index.html").read_text()
    cep_js = (ROOT / "AE/cep-extension/client/main.js").read_text()
    for field in ("stageShadow", "stageSoft", "stageRim"):
        assert field in cep_html and field in cep_js
    for flag in ("--shadow-opacity", "--shadow-softness",
                 "--rim-strength"):
        assert flag in cep_js
    assert "Retro Halation" in cep_html
    assert '"halation"' in app  # desktop custom-look slider
