"""Generate settings persistence/migration audit (v0.125.0).

Verified bugs: settings.json carried the Output Module choices
since v0.117.0 but desktop generate never wrote them and the
renderer never restored them (every launch silently reset to
sequence/PNG/MP4/H.264/CRF18); desktop numeric coercion turned
explicit CRF 0 into 18, accepted bool/negative trim (failing only
after model installs) and NaN/huge export_fps; corrupt stored
values were repaired silently with no explanation.
"""
import json
import math
import os

import pytest

from amvfx import desktop_api, settings as user_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_corrupt_settings_repaired_with_warnings():
    warnings = []
    out = user_settings.validate_settings({
        "output_mode": "banana", "video_crf": 999,
        "export_fps": -5, "exr_companion": "yes",
        "video_container": "mp4", "video_codec": "prores",
        "profile": "gpu"}, warnings)
    assert out["output_mode"] == "sequence"
    assert out["video_crf"] == 51 and out["export_fps"] == 0
    assert out["exr_companion"] is False
    assert out["video_codec"] == "h264"  # prores cannot go in mp4
    assert out["profile"] == "gpu"       # valid values untouched
    joined = "; ".join(warnings)
    for key in ("output_mode", "video_crf", "export_fps",
                "exr_companion", "video_codec"):
        assert key in joined


def test_valid_settings_have_no_warnings():
    warnings = []
    out = user_settings.validate_settings(
        {"output_mode": "video", "video_container": "mov",
         "video_codec": "prores", "video_crf": 0, "export_fps": 24},
        warnings)
    assert warnings == []
    assert out["video_crf"] == 0  # lossless survives validation


def test_load_settings_with_warnings_from_disk(user_dir):
    user_dir.mkdir(parents=True)
    (user_dir / "settings.json").write_text(json.dumps(
        {"output_mode": "video", "video_crf": "loud"}))
    settings, warnings = user_settings.load_settings_with_warnings()
    assert settings["output_mode"] == "video"
    assert settings["video_crf"] == 18
    assert any("video_crf" in w for w in warnings)
    # corrupt file: defaults + one plain warning, never a crash
    (user_dir / "settings.json").write_text("{not json")
    settings, warnings = user_settings.load_settings_with_warnings()
    assert settings == user_settings.DEFAULT_SETTINGS
    assert len(warnings) == 1 and "corrupt" in warnings[0]
    # missing file is normal first run: defaults, no warning
    (user_dir / "settings.json").unlink()
    assert user_settings.load_settings_with_warnings()[1] == []


def test_generate_numbers_preserve_crf_zero_and_defaults():
    nums = desktop_api._generate_numbers({"video_crf": 0})
    assert nums["video_crf"] == 0  # was silently coerced to 18
    assert nums["export_fps"] == 0.0 and nums["max_width"] == 0
    nums = desktop_api._generate_numbers(
        {"start_frame": "24", "end_frame": 48, "export_fps": 23.976})
    assert nums["start_frame"] == 24 and nums["export_fps"] == 23.976


@pytest.mark.parametrize("body", [
    {"video_crf": 52}, {"video_crf": -1}, {"video_crf": "loud"},
    {"video_crf": True}, {"video_crf": 1.5},
    {"start_frame": -5}, {"max_width": True}, {"max_frames": -1},
    {"start_frame": 48, "end_frame": 48},
    {"start_frame": 48, "end_frame": 24},
    {"export_fps": math.nan}, {"export_fps": math.inf},
    {"export_fps": 10000}, {"export_fps": -24},
])
def test_generate_numbers_reject_nonsense_before_preflight(body):
    with pytest.raises(ValueError) as exc:
        desktop_api._generate_numbers(body)
    assert next(iter(body)) in str(exc.value)  # names the field


def test_persist_generate_settings_roundtrip(user_dir):
    om = {"mode": "sequence",  # still forced sequence for this job
          "exr_companion": True, "image_format": "tiff",
          "video_container": "mov", "video_codec": "prores"}
    nums = desktop_api._generate_numbers(
        {"video_crf": 0, "export_fps": 24})
    saved = desktop_api._persist_generate_settings(
        "gpu", "video", om, nums)
    # requested mode stored, not the still-forced sequence
    assert saved["output_mode"] == "video"
    reloaded = user_settings.load_settings()
    assert reloaded["profile"] == "gpu"
    assert reloaded["video_container"] == "mov"
    assert reloaded["video_codec"] == "prores"
    assert reloaded["video_crf"] == 0
    assert reloaded["export_fps"] == 24
    assert reloaded["exr_companion"] is True
    assert reloaded["image_format"] == "tiff"


def test_renderer_restores_and_saves_generate_settings():
    js = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
    for needle in ('restoreSelect("gen-output-mode"',
                   'restoreSelect("gen-container"',
                   'restoreSelect("gen-codec"',
                   '$("gen-crf").value = s.video_crf',
                   "generateSettingsPatch",
                   "renderSettingsNote",
                   "settings_warnings",
                   'isWholeCrf(crfRaw)'):  # empty/fractional CRF != lossless
        assert needle in js, needle
    html = open(os.path.join(
        ROOT, "desktop/renderer/index.html")).read()
    assert 'id="gen-settings-note"' in html
