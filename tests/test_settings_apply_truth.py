"""Desktop settings-apply truth (Generate device/alpha, Relight OM).

Regressions: applySettings() ran on EVERY saveSettings() and
unconditionally reset the Relight job field to last_job_dir, so
changing any Generate/Settings control silently discarded a Relight
folder the user had typed/picked but not generated yet. The Generate
device, alpha-quality, collision-policy and resume choices were
never persisted: a restored GPU profile came back with the
high-quality alpha box unchecked (applying settings does not fire
the profile change handler), silently generating with the lite
alpha model. The Relight output module was not persisted either,
and an empty Relight CRF became Number("") === 0 (lossless)
instead of the validation Generate already had.
"""
import os

from amvfx import settings as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def test_generate_device_alpha_collision_resume_persist():
    out = S.validate_settings({
        "profile": "gpu", "device": "cpu", "alpha_quality": True,
        "collision_policy": "version", "resume": False})
    assert out["device"] == "cpu"
    assert out["alpha_quality"] is True
    assert out["collision_policy"] == "version"
    assert out["resume"] is False


def test_bad_generate_choices_repaired_with_warnings():
    warnings = []
    out = S.validate_settings(
        {"device": "quantum", "alpha_quality": "yes",
         "collision_policy": "explode", "resume": 1}, warnings)
    assert out["device"] == "auto"
    assert out["collision_policy"] == "overwrite"
    assert out["resume"] is True
    assert len(warnings) >= 3


def test_legacy_gpu_profile_migrates_alpha_quality_on():
    # settings saved before alpha_quality existed: GPU profile meant
    # the 1024 alpha model; restoring it unchecked was the bug.
    warnings = []
    out = S.validate_settings({"profile": "gpu"}, warnings)
    assert out["alpha_quality"] is True
    assert any("alpha" in w for w in warnings)
    # an explicit false is the user's choice and stays
    out = S.validate_settings(
        {"profile": "gpu", "alpha_quality": False})
    assert out["alpha_quality"] is False
    # lite legacy stays off, no warning noise
    warnings = []
    out = S.validate_settings({"profile": "lite"}, warnings)
    assert out["alpha_quality"] is False
    assert not any("alpha" in w for w in warnings)


def test_relight_output_module_persists_and_migrates():
    out = S.validate_settings({
        "relight_output_mode": "video",
        "relight_image_format": "tiff",
        "relight_video_container": "webm",
        "relight_video_codec": "prores",  # impossible pair
        "relight_video_crf": 999})
    assert out["relight_output_mode"] == "video"
    assert out["relight_image_format"] == "tiff"
    assert out["relight_video_container"] == "webm"
    assert out["relight_video_codec"] == "vp9"  # repaired to valid
    assert out["relight_video_crf"] == 51  # clamped


def test_apply_settings_never_clobbers_typed_relight_job():
    assert "appliedLastJobDir" in JS
    assert 'if (s.last_job_dir) $("rel-job").value = s.last_job_dir;' \
        not in JS


def test_renderer_restores_and_saves_new_choices():
    for marker in ('restoreSelect("gen-device"', '"gen-alpha-quality"',
                   'restoreSelect("gen-collision"', '"gen-resume"',
                   "alpha_quality:", "collision_policy:", "resume:",
                   'restoreSelect("rel-output-mode"',
                   "relight_output_mode:", "relight_video_crf:"):
        assert marker in JS, marker


def test_relight_empty_crf_refused_not_lossless():
    assert "rel-crf" in JS
    # renderRelight validates before runJob like Generate does
    body = JS.split("async function renderRelight")[1]
    assert 'isWholeCrf(crfRaw)' in body.split("runJob")[0]
