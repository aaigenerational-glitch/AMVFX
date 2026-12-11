"""v0.49.0: aspect-preserving character placement, custom looks
forever, desktop Stage & Looks API, LUT-size/missing-field bug fixes."""
import json

import numpy as np
import pytest

from amvfx import character_stage, desktop_api, io_utils, looks
from amvfx import settings as user_settings


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def _char(h=40, w=10):
    rgb = np.zeros((h, w, 3), np.float32)
    rgb[:, :] = (1.0, 0.0, 0.0)
    return rgb, np.ones((h, w), np.float32)


def test_placement_preserves_aspect_and_grounds_feet():
    char, alpha = _char()  # tall 4:1 character
    placed = character_stage.place_character(char, alpha, (100, 200),
                                             scale=0.5)
    box = placed["placement"]["box"]
    assert box[2:] == [12, 50]  # 50 tall, ~12.5 wide — not stretched
    assert box[1] + box[3] == 100  # feet on the plate's bottom edge
    assert placed["alpha"].max() == 1.0
    assert placed["alpha"][:, :50].sum() == 0  # centred, empty sides


def test_placement_depth_aware_and_clipped():
    char, alpha = _char()
    near = character_stage.place_character(char, alpha, (100, 100),
                                           depth_value=1.0)
    far = character_stage.place_character(char, alpha, (100, 100),
                                          depth_value=0.0)
    assert near["placement"]["scale"] > far["placement"]["scale"]
    off = character_stage.place_character(char, alpha, (50, 50),
                                          scale=2.0, center_x=0.0)
    assert off["alpha"].shape == (50, 50)  # overflow clipped, no crash
    with pytest.raises(ValueError):
        character_stage.place_character(char, alpha, (0, 50))
    with pytest.raises(ValueError):
        character_stage.place_character(char, alpha, (50, 50),
                                        scale=float("nan"))


def test_custom_looks_forever(user_dir):
    saved = user_settings.save_custom_look(
        {"name": "My Grade", "saturation": 1.4, "temperature": 0.3})
    assert saved["My Grade"]["saturation"] == 1.4
    assert user_settings.find_look("my grade").name == "My Grade"
    assert user_settings.find_look("Anime Pop").name == "Anime Pop"
    with pytest.raises(ValueError):  # cannot shadow a built-in
        user_settings.save_custom_look({"name": "anime pop"})
    with pytest.raises(ValueError):
        user_settings.find_look("nope")
    exported = user_settings.export_look("My Grade")
    user_settings.delete_custom_look("My Grade")
    assert user_settings.load_custom_looks() == {}
    user_settings.import_look(exported)
    assert "My Grade" in user_settings.load_custom_looks()
    # export/import user data carries looks too
    bundle = user_settings.export_user_data()
    assert "My Grade" in bundle["custom_looks"]
    # a future-schema / hand-edited file never wipes or poisons looks
    (user_dir / "custom_looks.json").write_text(json.dumps(
        {"amvfx_looks_schema": 99, "looks": {
            "Future": {"name": "Future", "gain": 9},
            "Junk": {"name": "Junk", "gain": "lots"}}}))
    loaded = user_settings.load_custom_looks()
    assert loaded["Future"]["gain"] == 3.0  # clamped by validation
    assert "Junk" not in loaded


def _write_png(path, arr):
    io_utils.save_png(str(path), arr)
    return str(path)


def test_desktop_stage_and_looks_api(user_dir, tmp_path):
    plate = _write_png(tmp_path / "plate.png",
                       np.full((60, 120, 3), 0.4, np.float32))
    char_rgb = np.zeros((40, 10, 3), np.float32)
    char_rgb[:, :] = (0.9, 0.2, 0.2)
    # RGBA cut-out via cv2-free path: save RGB + separate alpha pass
    char = _write_png(tmp_path / "char.png", char_rgb)
    alpha = _write_png(tmp_path / "alpha.png",
                       np.ones((40, 10), np.float32))
    code, payload = desktop_api.handle("POST", "/api/stage", {
        "character": char, "plate": plate, "alpha": alpha,
        "scale": 0.5, "look": "Anime Pop"})
    assert code == 200, payload
    assert payload["placement"]["box"][2] < 20  # aspect preserved
    img = io_utils.load_image(payload["path"])
    assert img.shape == (60, 120, 3)

    code, payload = desktop_api.handle(
        "POST", "/api/looks/previews", {"image": plate})
    assert code == 200 and len(payload["previews"]) == len(looks.BUILTIN_LOOKS)
    code, payload = desktop_api.handle("POST", "/api/custom-look", {
        "look": {"name": "Desk Grade", "contrast": 1.2}})
    assert code == 200 and "Desk Grade" in payload["custom_looks"]
    code, payload = desktop_api.handle("GET", "/api/looks")
    assert any(l["name"] == "Desk Grade" and l["custom"]
               for l in payload["looks"])
    code, payload = desktop_api.handle("POST", "/api/looks/apply", {
        "image": plate, "look": "Desk Grade", "export_cube": True})
    assert code == 200
    assert looks.read_cube(payload["exported_cube"]).shape[0] == 33


def test_api_missing_field_and_lut_size_are_clean_errors(user_dir):
    code, payload = desktop_api.handle("POST", "/api/job/start", {})
    assert code == 400 and "kind" in payload["error"]
    code, payload = desktop_api.handle("POST", "/api/stage", {})
    assert code == 400 and "character" in payload["error"]
    with pytest.raises(ValueError):
        looks.make_lut(looks.BUILTIN_LOOKS[0], size=None)
    with pytest.raises(ValueError):
        looks.make_lut(looks.BUILTIN_LOOKS[0], size=object())
