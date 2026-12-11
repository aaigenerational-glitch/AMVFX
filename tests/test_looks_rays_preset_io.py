"""v0.52.0: light-rays look + preset/look export-import API/UI."""
import numpy as np
import pytest

from amvfx import desktop_api, looks
from amvfx import settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


def test_rays_streak_below_bright_source_and_spare_dark():
    img = np.zeros((80, 60, 3), np.float32)
    img[4:10, 27:33] = 1.0  # bright window near top-centre
    out = looks.apply_look(img, looks.Look(rays=1.0))
    assert out[40, 30].max() > 0.05          # ray reaches below source
    assert out[40, 2].max() < out[40, 30].max()  # centred, not uniform
    dark = looks.apply_look(np.zeros((20, 20, 3), np.float32),
                            looks.Look(rays=1.0))
    assert dark.max() == 0.0                 # nothing bright, no rays


def test_god_rays_builtin_spatial_and_lut_strips_rays():
    look = looks.builtin_look("God Rays")
    assert look.rays > 0 and looks.has_spatial(look)
    lut = looks.make_lut(look, size=5)
    plain = looks.make_lut(
        looks.Look(**{**look.to_dict(), "glow": 0.0, "rays": 0.0}),
        size=5)
    assert np.allclose(lut, plain)  # spatial fields never smear the LUT
    # Old custom looks (no rays field) still load, rays defaulting off.
    assert looks.Look.from_dict({"name": "Old", "glow": 0.2}).rays == 0.0
    assert looks.Look(rays=5).validated().rays == 1.0  # clamped


def test_preset_export_import_via_desktop_api(user_dir):
    user_settings.save_custom_preset("Mine", {"exposure": 1.4})
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"export": "Mine"})
    assert code == 200 and payload["export"]["name"] == "Mine"
    user_settings.delete_custom_preset("Mine")
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"import": payload["export"]})
    assert code == 200 and payload["custom_presets"] == ["Mine"]
    assert user_settings.load_custom_presets() == {
        "Mine": {"exposure": 1.4}}


def test_empty_import_file_says_so_not_missing_name(user_dir):
    for route in ("/api/custom-preset", "/api/custom-look"):
        code, payload = desktop_api.handle("POST", route, {"import": {}})
        assert code == 400
        assert "not an AMVFX" in payload["error"], payload
    code, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"export": "nope"})
    assert code == 400 and "no custom preset" in payload["error"]
