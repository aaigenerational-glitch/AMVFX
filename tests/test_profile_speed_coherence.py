"""John 2026-12-15: AE panel lite+GPU passes exit 2; fastest
setting still ran alpha 1024. Pin both fixes + Ultra Fast."""
import numpy as np
import pytest

from amvfx import speed
from amvfx.desktop_api import _cohere_profile
from amvfx.pipeline import generate, validate_request


def test_fast_profiles_beat_stale_alpha_quality_checkbox():
    for profile in ("ultra", "speed"):
        eff = speed.resolve(profile, alpha_quality=True)
        assert eff["alpha_size"] == 512
        assert eff["alpha_quality"] is False
        assert eff["alpha_quality_ignored"] is True
    # Explicit alpha_size still wins; balanced checkbox still works.
    assert speed.resolve("speed", alpha_quality=True,
                         alpha_size=1024)["alpha_size"] == 1024
    assert speed.resolve("balanced",
                         alpha_quality=True)["alpha_size"] == 1024
    assert speed.resolve("quality",
                         alpha_quality=False)["alpha_size"] == 512


def test_ultra_profile_shape():
    eff = speed.resolve("ultra")
    assert eff["depth_size"] == 196
    assert eff["marigold_steps"] == 1
    assert eff["encode_preset"] == "ultrafast"
    assert eff["skip_duplicates"] is True
    assert eff["max_width_cap"] == 1280
    assert speed.resolve("balanced")["skip_duplicates"] is False


def test_cohere_profile_auto_switches():
    profile, note = _cohere_profile(
        "lite", ["alpha", "basecolor", "specular"])
    assert profile == "gpu" and "lite -> gpu" in note
    assert _cohere_profile("lite", ["alpha", "depth"]) == ("lite", None)
    assert _cohere_profile("gpu", ["basecolor"]) == ("gpu", None)
    assert _cohere_profile("lite", None) == ("lite", None)


def test_cli_error_names_the_flag():
    with pytest.raises(ValueError, match="--profile gpu"):
        validate_request("lite", ["basecolor"])


def test_panels_default_gpu_and_cohere():
    cep_html = open("AE/cep-extension/client/index.html").read()
    cep_js = open("AE/cep-extension/client/main.js").read()
    jsx = open("AE/AMVFX_Panel.jsx").read()
    app_js = open("desktop/renderer/app.js").read()
    index = open("desktop/renderer/index.html").read()
    assert "<option selected>gpu</option>" in cep_html
    assert "cohereProfile" in cep_js and "GPU_ONLY_PASSES" in cep_js
    assert '"--speed-profile"' in cep_js
    assert "profile.selection = 1" in jsx
    assert "--speed-profile" in jsx
    # Desktop profile change must not force alpha 1024 any more.
    assert 'gen-alpha-quality").checked = $("gen-profile")' not in app_js
    assert 'value="ultra"' in index


def test_ultra_reuses_duplicate_frames():
    frame = np.full((16, 16, 3), 0.2, dtype=np.float32)
    frame[:, :8] = (0.1, 0.8, 0.1)  # green screen half
    frames = [frame.copy() for _ in range(4)]
    out, provenance = generate(
        frames, profile="lite", passes=["alpha"],
        alpha_backend="chroma", speed_profile="ultra")
    assert len(out) == 4
    assert "ultra_duplicate_skip" in provenance
    assert provenance["ultra_duplicate_skip"]["alpha"].startswith("3/4")
