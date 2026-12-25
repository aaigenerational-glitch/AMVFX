"""Fractional FPS / CRF truth (Generate + Relight, v0.168.0).

export_fps is a float everywhere in the pipeline/API (23.976 and
29.97 are standard rates) but settings stored it as an int, so
validate_settings silently truncated 23.976 -> 23 with no warning:
the restored Generate tab then exported at a different rate than
the user dialled in.  Fractional CRF (18.5) was likewise silently
truncated in settings, while the desktop checks accepted it and
the API then rejected it as not-a-whole-number mid-flow.
"""
import math
from pathlib import Path

from amvfx import settings as S

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "desktop/renderer/app.js").read_text()
INDEX = (ROOT / "desktop/renderer/index.html").read_text()


def test_fractional_export_fps_survives_settings_round_trip():
    warnings = []
    out = S.validate_settings({"export_fps": 23.976}, warnings)
    assert out["export_fps"] == 23.976
    assert warnings == []


def test_export_fps_clamp_and_garbage_warn():
    warnings = []
    out = S.validate_settings({"export_fps": 300}, warnings)
    assert out["export_fps"] == 240
    assert any("export_fps" in w for w in warnings)
    for bad in (float("inf"), float("nan"), True, "fast"):
        warnings = []
        out = S.validate_settings({"export_fps": bad}, warnings)
        assert out["export_fps"] == 0, bad
        assert any("export_fps" in w for w in warnings), bad


def test_fractional_crf_repair_is_warned_not_silent():
    for key in ("video_crf", "relight_video_crf"):
        warnings = []
        out = S.validate_settings({key: 18.5}, warnings)
        assert isinstance(out[key], int) and 0 <= out[key] <= 51
        assert any(key in w and "whole" in w for w in warnings), key


