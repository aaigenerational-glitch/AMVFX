"""Relight settings range-clamping (v0.132.0).

Finite is not renderable: imported/API/CLI settings with extreme
values overflowed float32 shading into NaN pixels (intensity=1e308),
crashed with a misleading "depth contains NaN/inf" error
(depth_gamma<=0), or washed the frame white (negative rim_power).
from_dict/apply_overrides now clamp to generous renderable ranges
and record every pull-back in settings.adjustments; relight_frame
re-cleans directly-constructed settings and never emits NaN.
"""
import warnings

import numpy as np
import pytest

from amvfx import relight
from amvfx.relight import RelightSettings, relight_frame

SRC = (np.random.RandomState(7).rand(24, 24, 3) * 255).astype(np.uint8)
PASSES = {
    "depth": np.linspace(0, 1, 24 * 24, dtype=np.float32).reshape(24, 24),
    "normal": np.tile([0.5, 0.5, 1.0], (24, 24, 1)).astype(np.float32),
    "alpha": np.ones((24, 24), np.float32),
}


def render(settings):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = np.asarray(relight_frame(SRC, PASSES, settings))
    assert np.isfinite(out).all()
    return out


@pytest.mark.parametrize("data", [
    {"key": {"intensity": 1e308}},
    {"exposure": 1e308},
    {"depth_gamma": -1},
    {"depth_gamma": 0},
    {"rim_power": -3},
    {"depth_strength": 1e308},
    {"normal_strength": 1e308},
    {"ambient_intensity": 1e308},
    {"lights": [{"name": "key", "distance": 1e308, "radius": -5}]},
    {"animation": {"end": {"key": {"intensity": 1e308},
                           "exposure": -5}}},
])
def test_extreme_imported_settings_render_finite(data):
    settings = RelightSettings.from_dict(data)
    assert settings.adjustments  # the clamp is reported, not silent
    render(relight.interpolated_settings(settings, 1.0))


def test_adjustment_names_field_and_value():
    settings = RelightSettings.from_dict({"key": {"intensity": 1e308}})
    assert settings.light("key").intensity == 100.0
    assert any("key.intensity" in a for a in settings.adjustments)


def test_legitimate_settings_untouched():
    data = {"exposure": 1.4, "depth_gamma": 0.8,
            "key": {"azimuth": 290, "elevation": -25, "intensity": 2.5}}
    settings = RelightSettings.from_dict(data)
    assert settings.adjustments == []
    assert settings.exposure == 1.4
    assert settings.light("key").elevation == -25


def test_builtin_presets_round_trip_without_adjustment():
    for name in relight.preset_names():
        preset = relight.preset_settings(name)
        again = RelightSettings.from_dict(preset.to_dict())
        assert again.adjustments == [], name
        assert again.to_dict() == preset.to_dict(), name


def test_adjustments_not_serialised():
    settings = RelightSettings.from_dict({"exposure": 1e308})
    assert "adjustments" not in settings.to_dict()


def test_directly_constructed_settings_cannot_poison_frame():
    settings = RelightSettings()
    settings.depth_gamma = -1
    settings.exposure = float("inf")
    settings.light("key").intensity = 1e308
    render(settings)


def test_apply_overrides_clamps_and_reports():
    settings = RelightSettings()
    relight.apply_overrides(
        settings, ["depth_gamma=-1", "key.intensity=1e308",
                   "cel_steps=4", "key.color=#ff0000"])
    assert settings.depth_gamma == 0.05
    assert settings.light("key").intensity == 100.0
    assert settings.cel_steps == 4
    assert settings.light("key").color == "#ff0000"
    assert len(settings.adjustments) == 2
    render(settings)


def test_apply_overrides_rejects_structural_fields():
    settings = RelightSettings()
    with pytest.raises(ValueError):
        relight.apply_overrides(settings, ["lights=[]"])
    with pytest.raises(ValueError):
        relight.apply_overrides(settings, ["key.name=hacked"])


def test_default_render_unchanged():
    a = relight_frame(SRC, PASSES, RelightSettings())
    b = relight_frame(SRC, PASSES, RelightSettings.from_dict({}))
    assert np.array_equal(a, b)
