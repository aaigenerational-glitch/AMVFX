"""v0.235.0: split/rejoin scenes + temporal deflicker.

Split/Rejoin (CEP + ScriptUI): from the manifest's scene_cuts,
Split builds one comp per shot with the pass layers trimmed to
that shot's frames; Rejoin sequences the scene comps into a
master comp. No cuts is a named guard that creates nothing.

Temporal deflicker: opt-in EMA strength (default 0 = off)
smoothing depth (and lite normal/AO derived from it) and
Marigold normals, resetting at scene cuts and holding held
frames exact; threaded through pipeline, resume fingerprint,
settings and the CLI.
"""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import cli, io_utils, pipeline, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.path.join(ROOT, "AE", "cep-extension", "host",
                    "AMVFX_Host.jsx")
PANEL = os.path.join(ROOT, "AE", "AMVFX_Panel.jsx")
MAIN = os.path.join(ROOT, "AE", "cep-extension", "client",
                    "main.js")
HTML = os.path.join(ROOT, "AE", "cep-extension", "client",
                    "index.html")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


# ---- temporal deflicker (unit) ---------------------------------

def _const(value, shape=(4, 4)):
    return np.full(shape, value, np.float32)


def test_deflicker_reduces_flicker():
    raw = [_const(v) for v in (0.4, 0.6, 0.4, 0.6, 0.4, 0.6)]
    out = pipeline._temporal_deflicker(raw, 0.5)
    raw_jumps = [abs(float(b.mean()) - float(a.mean()))
                 for a, b in zip(raw, raw[1:])]
    out_jumps = [abs(float(b.mean()) - float(a.mean()))
                 for a, b in zip(out, out[1:])]
    assert max(out_jumps) < max(raw_jumps)
    assert float(np.std([o.mean() for o in out[2:]])) < \
        float(np.std([r.mean() for r in raw[2:]]))
    # First frame is its own estimate; strength 0 is identity.
    assert float(out[0].mean()) == pytest.approx(0.4)
    off = pipeline._temporal_deflicker(raw, 0.0)
    assert all(np.array_equal(a, b) for a, b in zip(off, raw))
    assert off[0] is not raw[0]


def test_deflicker_cut_not_blended():
    raw = [_const(v) for v in (0.0, 0.0, 1.0, 0.0)]
    out = pipeline._temporal_deflicker(
        raw, 0.9, scene_cuts=[2])
    # Cut frame is exactly its raw estimate, unblended with the
    # previous shot; the next frame blends from the cut frame.
    assert float(out[2].mean()) == pytest.approx(1.0)
    assert float(out[3].mean()) == pytest.approx(0.9)
    # Without the recorded cut the same frame would blend.
    blended = pipeline._temporal_deflicker(raw, 0.9)
    assert float(blended[2].mean()) == pytest.approx(0.1)


def test_deflicker_hold_frames_stay_exact():
    raw = [_const(v) for v in (0.2, 0.8, 0.8, 0.8)]
    out = pipeline._temporal_deflicker(
        raw, 0.5, hold_mask=[False, False, True, False])
    # Held frame copies the previous output exactly (no drift
    # toward the raw estimate on a held drawing)...
    assert np.array_equal(out[2], out[1])
    # ...and the next new drawing blends from that state.
    assert float(out[3].mean()) == pytest.approx(
        0.5 * 0.8 + 0.5 * float(out[1].mean()))


def test_deflicker_normal_renormalised():
    # Two opposing-ish unit normals; the blend must stay unit.
    a = np.tile(np.array([1.0, 0.5, 0.5], np.float32), (4, 4, 1))
    b = np.tile(np.array([0.5, 1.0, 0.5], np.float32), (4, 4, 1))
    out = pipeline._temporal_deflicker(
        [a, b], 0.5, renormalise_normal=True)
    vec = out[1] * 2.0 - 1.0
    lengths = np.sqrt(np.sum(vec * vec, axis=2))
    assert np.allclose(lengths, 1.0, atol=1e-5)


def test_deflicker_strength_validation():
    assert pipeline.validate_temporal_deflicker(None) == 0.0
    assert pipeline.validate_temporal_deflicker(0.9) == 0.9
    for bad in (True, "0.5", -0.1, 0.91, float("nan"),
                float("inf")):
        with pytest.raises(ValueError,
                           match="temporal_deflicker"):
            pipeline.validate_temporal_deflicker(bad)


# ---- temporal deflicker (generate / fingerprint / settings) ----

class _FakeDepth:
    """Depth model whose estimate flickers 0.3/0.7 per call."""

    def __init__(self, device=None, size=None):
        self.device_info = {"provider": "fake"}
        self.calls = 0

    def raw_depth(self, frame):
        value = 0.3 if self.calls % 2 == 0 else 0.7
        self.calls += 1
        grad = np.linspace(0, 0.01, frame.shape[1],
                           dtype=np.float32)
        return np.full(frame.shape[:2], value,
                       np.float32) + grad[None, :]


def _moving_frames(count=6):
    # Small uniform change per frame: not a hold, not a cut.
    return [np.full((16, 20, 3), 0.40 + 0.02 * i, np.float32)
            for i in range(count)]


def test_generate_deflicker_depth_and_report(monkeypatch):
    monkeypatch.setattr("amvfx.backends.DepthAnythingOnnx",
                        _FakeDepth)
    frames = _moving_frames()
    plain, plain_prov = pipeline.generate(
        frames, passes=["source", "depth", "normal", "ao"])
    smooth, prov = pipeline.generate(
        frames, passes=["source", "depth", "normal", "ao"],
        temporal_deflicker=0.5)
    plain_means = [float(d["depth"].mean()) for d in plain]
    smooth_means = [float(d["depth"].mean()) for d in smooth]
    assert np.std(smooth_means[2:]) < np.std(plain_means[2:])
    report = prov["temporal_deflicker"]
    assert report["strength"] == 0.5
    assert report["applied"] is True
    assert report["smoothed"] == ["depth"]
    assert report["reset_frames"] == []
    assert "temporal deflicker" in prov["depth"]
    assert "deflickered" in prov["normal"]
    # Default off: recorded, not applied, no claim.
    assert plain_prov["temporal_deflicker"]["applied"] is False
    assert plain_prov["temporal_deflicker"]["smoothed"] == []


def test_generate_deflicker_cut_reset_integration(monkeypatch):
    monkeypatch.setattr("amvfx.backends.DepthAnythingOnnx",
                        _FakeDepth)
    frames = _moving_frames(3) + [
        np.full((16, 20, 3), 0.95, np.float32),
        np.full((16, 20, 3), 0.93, np.float32)]
    _per, prov = pipeline.generate(
        frames, passes=["depth"], temporal_deflicker=0.5)
    assert prov["scene_cuts"] == [3]
    assert prov["temporal_deflicker"]["reset_frames"] == [3]


def _fingerprint(tmp_path, name="clip.mp4", **over):
    clip = tmp_path / name
    if not clip.exists():
        clip.write_bytes(b"fake")
    kw = dict(
        profile="lite", passes=["depth"], alpha_quality=False,
        marigold_steps=0, normal_format="opengl",
        normal_backend="auto", alpha_backend="birefnet",
        key_color="green", key_similarity=0.25,
        key_smoothness=0.15, max_frames=0, max_width=0,
        start_frame=0, end_frame=0, output_mode="sequence",
        exr_companion=False, image_format="png",
        video_container="mp4", video_codec="h264", video_crf=18,
        export_fps=0, device="auto",
        speed_settings={"alpha_size": 512, "depth_size": 384,
                        "marigold_steps": 4,
                        "encode_preset": "medium",
                        "hold_threshold": 0.0005,
                        "keep_blinks": True,
                        "alpha_quality": False})
    kw.update(over)
    return pipeline.request_fingerprint(str(clip), **kw)


def test_fingerprint_deflicker_canonicalisation(tmp_path):
    on = _fingerprint(tmp_path, temporal_deflicker=0.5)
    off = _fingerprint(tmp_path)
    assert on["temporal_deflicker"] == 0.5
    assert off["temporal_deflicker"] == 0.0
    assert on != off  # deflickered job never resumes a plain one
    # Source-only video: deflicker decides nothing -> None, and
    # the strength cannot bust resume there.
    src = _fingerprint(tmp_path, passes=["source"],
                       temporal_deflicker=0.5)
    assert src["temporal_deflicker"] is None
    # Still depth job: one frame, nothing to smooth -> None.
    still = _fingerprint(tmp_path, name="still.png",
                         temporal_deflicker=0.5)
    assert still["temporal_deflicker"] is None
    # GPU normal-only: Marigold normals are smoothed.
    gpu = _fingerprint(tmp_path, profile="gpu",
                       passes=["normal"], temporal_deflicker=0.5)
    assert gpu["temporal_deflicker"] == 0.5
    # NormalCrafter replaces normals: no claim, canonical None.
    nc = _fingerprint(tmp_path, profile="gpu",
                      passes=["normal"],
                      normal_backend="normalcrafter",
                      temporal_deflicker=0.5)
    assert nc["temporal_deflicker"] is None
    with pytest.raises(ValueError, match="temporal_deflicker"):
        _fingerprint(tmp_path, temporal_deflicker=2.0)


def test_settings_deflicker_default_and_clamp():
    assert settings.DEFAULT_SETTINGS["temporal_deflicker"] == 0.0
    out = settings.validate_settings({"temporal_deflicker": 0.5})
    assert out["temporal_deflicker"] == 0.5
    warnings = []
    out = settings.validate_settings(
        {"temporal_deflicker": 5}, warnings)
    assert out["temporal_deflicker"] == 0.9 and warnings
    # A bool must never switch it on (float-settings path).
    warnings = []
    out = settings.validate_settings(
        {"temporal_deflicker": True}, warnings)
    assert out["temporal_deflicker"] == 0 and warnings


def test_cli_deflicker_flag_and_validation(tmp_path, capsys):
    src = tmp_path / "clip.png"
    io_utils.save_png(str(src),
                      np.full((16, 20, 3), 0.5, np.float32))
    out = str(tmp_path / "job_amvfx")
    assert cli.main([str(src), "-o", out, "--passes", "source",
                     "--temporal-deflicker", "0.5"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    # Still/source-only: strength recorded, honestly not applied.
    assert manifest["temporal_deflicker"]["strength"] == 0.5
    assert manifest["temporal_deflicker"]["applied"] is False
    assert manifest["request"]["temporal_deflicker"] is None
    with pytest.raises(SystemExit):
        cli.main([str(src), "-o", out, "--passes", "source",
                  "--temporal-deflicker", "1.5"])


# ---- split / rejoin scenes (static / node) ---------------------

@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_scene_plan_logic_both_hosts():
    for path in (HOST, PANEL):
        src = _read(path)
        start = src.index("function amvfxScenePlan")
        end = src.index("function amvfxSceneCompName")
        script = src[start:end] + """
console.log(JSON.stringify({
  none: amvfxScenePlan(null),
  noCuts: amvfxScenePlan({frames: 10, scene_cuts: []}),
  badFrames: amvfxScenePlan({frames: 0, scene_cuts: [3]}),
  ok: amvfxScenePlan({frames: 10, scene_cuts: [7, 3, 3, 0, 10, "x"]})
}));"""
        r = subprocess.run(["node", "-e", script],
                           capture_output=True, text=True,
                           timeout=30)
        assert r.returncode == 0, (path, r.stderr)
        out = json.loads(r.stdout.strip().splitlines()[-1])
        assert "manifest" in out["none"]["error"]
        assert "No scene cuts" in out["noCuts"]["error"]
        assert "Nothing was created" in out["noCuts"]["error"]
        assert "frame count" in out["badFrames"]["error"]
        assert out["ok"]["cuts"] == [3, 7]
        assert out["ok"]["ranges"] == [[0, 3], [3, 7], [7, 10]]
        assert out["ok"]["dropped"] == 4


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_jsx_copies_parse_with_node(tmp_path):
    # ExtendScript is ES3 JS: node --check on .js copies proves
    # the shipped .jsx files at least parse.
    for name, path in (("host", HOST), ("panel", PANEL)):
        copy = tmp_path / f"{name}.js"
        copy.write_text(_read(path), encoding="utf-8")
        r = subprocess.run(["node", "--check", str(copy)],
                           capture_output=True, text=True,
                           timeout=30)
        assert r.returncode == 0, (path, r.stderr)
    r = subprocess.run(["node", "--check", MAIN],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_split_rejoin_host_wiring_static():
    for path in (HOST, PANEL):
        src = _read(path)
        for token in ("amvfxScenePlan", "amvfxBuildSceneComps",
                      "amvfxFindSceneComps",
                      "amvfxBuildMasterComp", "_Scene", "_Master",
                      "copyToComp", "layer.startTime = -start / fps",
                      "layer.inPoint = 0",
                      "layer.outPoint = dur",
                      "No scene cuts", "Nothing was created",
                      "run Split Scenes first",
                      "Missing scene comp"):
            assert token in src, (path, token)
    host = _read(HOST)
    assert "function amvfxSplitScenesJson" in host
    assert "function amvfxRejoinScenesJson" in host
    # Guard before import: the plan check precedes building the
    # pass comp inside the split entry point.
    split = host[host.index("function amvfxSplitScenesJson"):]
    split = split[:split.index("function amvfxRejoinScenesJson")]
    assert split.index("amvfxScenePlan") < \
        split.index("amvfxBuildPassComp")
    panel = _read(PANEL)
    assert '"Split Scenes (one comp per shot)"' in panel
    assert '"Rejoin Scenes (master comp)"' in panel
    assert "btnSplit.onClick" in panel
    assert "btnRejoin.onClick" in panel


def test_version_0_239_0_everywhere():
    assert _read(os.path.join(ROOT, "VERSION")).strip() == \
        "0.307.0"
    from amvfx import __version__
    assert __version__ == "0.307.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.307.0" in _read(os.path.join(ROOT, rel)), rel
    assert "(0, 307, 0)" in _read(os.path.join(
        ROOT, "Blender Export/amvfx_blender_export/"
              "__init__.py"))
    assert "## v0.238.0" in _read(
        os.path.join(ROOT, "CHANGELOG.md"))


def test_split_rejoin_cep_client_wiring_static():
    html = _read(HTML)
    assert 'id="splitScenes"' in html
    assert 'id="rejoinScenes"' in html
    js = _read(MAIN)
    assert '"amvfxSplitScenesJson"' in js
    assert '"amvfxRejoinScenesJson"' in js
    assert "sceneAction" in js
    # Busy guard covers the new buttons like the import buttons.
    assert '"splitScenes"' in js and '"rejoinScenes"' in js
