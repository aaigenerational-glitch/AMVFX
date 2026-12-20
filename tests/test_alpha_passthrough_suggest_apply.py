"""Alpha passthrough (stills) + Suggest Apply (queue #9/#4).

alpha_source auto|input|model|chroma: a still's non-opaque
embedded alpha passes through as the alpha pass under auto/input
(no alpha model), transparent pixels are neutral-filled before
model stages, provenance + resume fingerprint record the
effective source, and explicit input on video / an alpha-less
still refuses with the fix named. Suggest Settings gains an
Apply button in the desktop (sets the speed-profile control,
saves, re-probes; never auto-applies) over the structured
preflight suggestion {speed_profile, reason, hold_ratio}."""
import json

import numpy as np
import pytest

from amvfx import pipeline, preflight
from amvfx import settings as user_settings


def _rgba_still(path):
    import cv2
    img = np.zeros((32, 32, 4), np.uint8)      # BGRA
    img[:, :] = (0, 0, 255, 0)                 # red garbage, clear
    img[8:24, 8:24] = (0, 255, 0, 255)         # green, opaque
    img[0:4, 0:4] = (255, 0, 0, 128)           # blue, half alpha
    cv2.imwrite(str(path), img)
    return str(path)


def _rgb_still(path):
    import cv2
    cv2.imwrite(str(path), np.full((32, 32, 3), 90, np.uint8))
    return str(path)


def _video(path, frames=6):
    import cv2
    writer = cv2.VideoWriter(str(path),
                             cv2.VideoWriter_fourcc(*"mp4v"),
                             24, (64, 64))
    frame = np.full((64, 64, 3), (30, 200, 30), np.uint8)
    frame[16:48, 16:48] = (200, 30, 30)
    for _ in range(frames):
        writer.write(frame)
    writer.release()
    return str(path)


def test_resolve_alpha_source_truth_table():
    r = pipeline.resolve_alpha_source
    assert pipeline.validate_alpha_source(None) == "auto"
    assert pipeline.validate_alpha_source(" Input ") == "input"
    with pytest.raises(ValueError):
        pipeline.validate_alpha_source("sideways")
    # auto: non-opaque embedded matte -> input; opaque channel is
    # not a matte -> model; legacy chroma backend wins under auto.
    assert r("auto", "birefnet", True, True) == "input"
    assert r("auto", "birefnet", True, False) == "model"
    assert r("auto", "birefnet", False, False) == "model"
    assert r("auto", "chroma", True, True) == "chroma"
    assert r("auto", "birefnet", None, None, is_video=True) == "model"
    # Explicit sources win over the backend.
    assert r("model", "chroma", True, True) == "model"
    assert r("chroma", "birefnet", True, True) == "chroma"
    assert r("input", "chroma", True, False) == "input"
    # Explicit input refuses video / alpha-less still, fix named.
    with pytest.raises(ValueError, match="alpha_source=auto/model"):
        r("input", "birefnet", is_video=True)
    with pytest.raises(ValueError, match="RGBA still"):
        r("input", "birefnet", has_alpha_channel=False)


def test_neutral_fill_transparent():
    frame = np.array([[[1.0, 0.0, 0.0], [0.2, 0.4, 0.6],
                       [0.0, 1.0, 0.0]]], np.float32)
    alpha = np.array([[0.0, 1.0, 0.5]], np.float32)
    filled = pipeline.neutral_fill_transparent(frame, alpha)
    assert np.allclose(filled[0, 0], [0.5, 0.5, 0.5])   # garbage gone
    assert np.allclose(filled[0, 1], frame[0, 1])       # opaque exact
    assert np.allclose(filled[0, 2], [0.25, 0.75, 0.25])


class _StubDepth:
    seen = []

    def __init__(self, device="auto", size=0):
        self.device_info = {"provider": "CPUExecutionProvider"}

    def raw_depth(self, frame):
        _StubDepth.seen.append(frame.copy())
        return np.full(frame.shape[:2], 0.5, np.float32)


def test_generate_passthrough_no_alpha_model_neutral_fill(monkeypatch):
    import amvfx.backends as backends
    monkeypatch.setattr(backends, "DepthAnythingOnnx", _StubDepth)

    def _boom(*a, **k):
        raise AssertionError("alpha model must not run")
    monkeypatch.setattr(backends, "BiRefNetOnnx", _boom)
    _StubDepth.seen = []
    frame = np.zeros((16, 16, 3), np.float32)
    frame[:, :] = (1.0, 0.0, 0.0)          # garbage under clear area
    frame[4:12, 4:12] = (0.0, 1.0, 0.0)
    alpha = np.zeros((16, 16), np.float32)
    alpha[4:12, 4:12] = 1.0
    alpha[0, 0] = 0.5
    results, provenance = pipeline.generate(
        [frame], profile="lite",
        passes=["source", "alpha", "depth"],
        alpha_source="auto", input_alpha=alpha)
    assert np.array_equal(results[0]["alpha"], alpha)  # exact matte
    assert np.array_equal(results[0]["source"], frame)  # original RGB
    seen = _StubDepth.seen[0]               # depth saw neutral fill
    assert np.allclose(seen[15, 15], [0.5, 0.5, 0.5])
    assert np.allclose(seen[8, 8], [0.0, 1.0, 0.0])
    assert provenance["alpha_source"] == "auto"
    assert provenance["alpha_source_effective"] == "input"
    assert "passthrough" in provenance["alpha"]
    # Explicit input with no matte supplied refuses, fix named.
    with pytest.raises(ValueError, match="alpha channel"):
        pipeline.generate([frame], passes=["alpha"],
                          alpha_source="input")


def test_generate_model_source_fills_and_notes_ignored_alpha(
        monkeypatch):
    import amvfx.backends as backends

    class _StubAlpha:
        seen = []

        def __init__(self, quality=False, device="auto", size=0):
            self.device_info = {"provider": "CPUExecutionProvider"}

        def alpha(self, frame):
            _StubAlpha.seen.append(frame.copy())
            return np.full(frame.shape[:2], 0.25, np.float32)
    monkeypatch.setattr(backends, "BiRefNetOnnx", _StubAlpha)
    frame = np.full((8, 8, 3), (1.0, 0.0, 0.0), np.float32)
    alpha = np.zeros((8, 8), np.float32)
    results, provenance = pipeline.generate(
        [frame], profile="lite", passes=["alpha"],
        alpha_source="model", input_alpha=alpha)
    assert np.allclose(results[0]["alpha"], 0.25)   # model's, not file
    assert np.allclose(_StubAlpha.seen[0], 0.5)     # neutral-filled
    assert provenance["alpha_source_effective"] == "model"
    assert "not used as the alpha pass" in provenance["input_alpha"]


def test_run_rgba_still_auto_passthrough_manifest_resume(tmp_path):
    import cv2
    src = _rgba_still(tmp_path / "in.png")
    manifest = pipeline.run(src, str(tmp_path / "job"),
                            passes=["source", "alpha"])
    assert manifest["alpha_source"] == "auto"
    assert manifest["alpha_source_effective"] == "input"
    assert manifest["alpha_backend"] == "input"
    assert manifest["request"]["alpha_source"] == "input"
    assert manifest["provenance"]["alpha_source_effective"] == "input"
    assert "passthrough" in manifest["provenance"]["alpha"]
    assert not any("embedded" in w for w in manifest["warnings"])
    alpha = cv2.imread(str(tmp_path / "job" / "alpha"
                           / "frame_0000.png"),
                       cv2.IMREAD_UNCHANGED)
    assert alpha[0, 0] == 128 and alpha[16, 16] == 255
    assert alpha[28, 28] == 0
    # Identical re-run resumes; switching the effective source
    # (chroma) is a different job and regenerates.
    again = pipeline.run(src, str(tmp_path / "job"),
                         passes=["source", "alpha"])
    assert again["resumed"] is True
    chroma = pipeline.run(src, str(tmp_path / "job"),
                          passes=["source", "alpha"],
                          alpha_source="chroma")
    assert chroma["resumed"] is False
    assert chroma["alpha_source_effective"] == "chroma"
    assert chroma["request"]["alpha_source"] == "chroma"
    assert any("embedded" in w for w in
               chroma["preflight"]["warnings"])


def test_run_input_refused_for_rgb_still_and_video(tmp_path):
    rgb = _rgb_still(tmp_path / "in.png")
    with pytest.raises(ValueError, match="RGBA still"):
        pipeline.run(rgb, str(tmp_path / "job"), passes=["alpha"],
                     alpha_source="input")
    vid = _video(tmp_path / "clip.mp4")
    with pytest.raises(ValueError, match="stills|RGBA still"):
        pipeline.run(vid, str(tmp_path / "job2"), passes=["alpha"],
                     alpha_source="input")
    # Preflight says the same, as an error with the fix named.
    report = preflight.check_generate(
        vid, str(tmp_path / "job2"), passes=["alpha"],
        alpha_source="input")
    assert report["ok"] is False
    assert any("alpha_source=input" in e for e in report["errors"])
    assert report["info"]["alpha_source"]["requested"] == "input"


def test_preflight_alpha_source_and_suggestion(tmp_path):
    src = _rgba_still(tmp_path / "in.png")
    report = preflight.check_generate(
        src, str(tmp_path / "job"), passes=["source", "alpha"])
    assert report["ok"]
    assert report["info"]["alpha_source"] == {
        "requested": "auto", "effective": "input"}
    assert not any("embedded" in w for w in report["warnings"])
    assert "alpha input passthrough" in \
        preflight.summary_line(report)
    # Structured suggestion on a held video clip.
    vid = _video(tmp_path / "held.mp4", frames=12)
    report = preflight.check_generate(
        vid, str(tmp_path / "job2"), passes=["source", "alpha"],
        alpha_source="chroma")
    sug = report["info"]["suggestion"]
    assert sug is not None
    assert sug["speed_profile"] in ("ultra", "speed", "balanced",
                                    "quality")
    assert sug["reason"] and sug["hold_ratio"] >= 0.9
    # Desktop preflight mirrors suggestion + alpha_source top-level.
    from amvfx import desktop_api
    code, payload = desktop_api.handle(
        "POST", "/api/preflight",
        {"input": vid, "out": str(tmp_path / "job2"),
         "alpha_source": "chroma"})
    assert code == 200
    assert payload["suggestion"]["speed_profile"] == \
        sug["speed_profile"]
    assert payload["suggestion"]["hold_ratio"] == sug["hold_ratio"]
    assert payload["alpha_source"]["effective"] == "chroma"
    code, payload = desktop_api.handle(
        "POST", "/api/preflight",
        {"input": vid, "alpha_source": "sideways"})
    assert code == 400 and "alpha_source" in payload["error"]


def test_settings_cli_desktop_threading(tmp_path, capsys):
    assert user_settings.DEFAULT_SETTINGS["alpha_source"] == "auto"
    warnings = []
    fixed = user_settings.validate_settings(
        {"alpha_source": "input"}, warnings)
    assert fixed["alpha_source"] == "input"
    fixed = user_settings.validate_settings(
        {"alpha_source": "sideways"}, warnings)
    assert fixed["alpha_source"] == "auto" and warnings

    from amvfx import cli, desktop_api
    assert desktop_api._alpha_source({}) == "auto"
    assert desktop_api._alpha_source(
        {"alpha_source": "chroma"}) == "chroma"
    with pytest.raises(ValueError):
        desktop_api._alpha_source({"alpha_source": "x"})

    src = _rgba_still(tmp_path / "in.png")
    rc = cli.main([src, "-o", str(tmp_path / "job"),
                   "--passes", "source,alpha",
                   "--alpha-source", "input"])
    assert rc == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["alpha_source_effective"] == "input"
    # Conflicting legacy backend is refused, not silently dropped.
    with pytest.raises(SystemExit):
        cli.main([src, "-o", str(tmp_path / "job2"),
                  "--alpha-source", "model",
                  "--alpha-backend", "chroma"])

    app_js = open("desktop/renderer/app.js").read()
    index = open("desktop/renderer/index.html").read()
    api = open("amvfx/desktop_api.py").read()
    assert 'id="gen-alpha-source"' in index
    assert "gen-alpha-source" in app_js
    assert "alpha_source=alpha_source" in api
    # Suggest Apply: button exists, click sets control + saves +
    # re-probes, and the probe path only renders the button
    # (never assigns the speed profile itself).
    assert 'id="gen-apply-suggestion"' in index
    assert "gen-apply-suggestion" in app_js
    apply_block = app_js.split(
        '$("gen-apply-suggestion").addEventListener')[1] \
        .split("async function probeGenerateInput")[0]
    assert '$("gen-speed-profile").value = profile' in apply_block
    assert "saveSettings(generateSettingsPatch())" in apply_block
    assert "probeGenerateInput(path" in apply_block
    probe_block = app_js.split(
        "async function probeGenerateInput")[1] \
        .split("// generate: preview chosen clip")[0]
    assert '$("gen-speed-profile").value =' not in probe_block
    assert "renderSuggestion(sug, path)" in probe_block
    assert "nothing changed yet" in probe_block
