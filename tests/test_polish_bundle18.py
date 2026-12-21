"""Overnight bundle 18 (v0.278.0): audio waveform/volume +
passthrough truth, CC HDR/wide-gamut notes + soft clip +
gamut warning scope, Relight volumetric cones + light linking.

DOM behaviour verified in a jsdom harness during the build;
these pins keep the contract from drifting. Engine tests use
real ffmpeg-generated media and the real relight/effects
compositors, not string checks alone.
"""
import os
import shutil
import subprocess

import numpy as np
import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _make_clip(path, audio=True, seconds=1.0):
    cmd = [FFMPEG, "-y", "-f", "lavfi", "-i",
           f"testsrc=size=64x48:rate=12:duration={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i",
                f"sine=frequency=440:duration={seconds}",
                "-af", "volume=6", "-shortest", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True, capture_output=True)
    return str(path)


# ---- Audio waveform + passthrough -------------------------------

def test_peaks_from_samples_buckets():
    from amvfx import audio
    t = np.linspace(0, 40, 8000)
    peaks = audio.peaks_from_samples(np.sin(t), buckets=16)
    assert peaks["buckets"] == 16
    assert peaks["peak"] == pytest.approx(1.0, abs=0.01)
    assert max(peaks["max"]) > 0.9 and min(peaks["min"]) < -0.9
    assert audio.peaks_from_samples([], 16)["buckets"] == 0
    # Bucket clamp: a hostile caller cannot ask for a megabyte.
    assert audio.peaks_from_samples(np.zeros(10), 10 ** 9)[
        "buckets"] == 2000


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg not available")
def test_waveform_peaks_measures_real_audio(tmp_path):
    from amvfx import audio
    clip = _make_clip(tmp_path / "with.mp4", audio=True)
    result = audio.waveform_peaks(clip, buckets=32)
    assert result["has_audio"] is True
    assert result["buckets"] == 32
    assert result["peak"] > 0.5
    assert result["duration"] == pytest.approx(1.0, abs=0.2)
    silent = _make_clip(tmp_path / "silent.mp4", audio=False)
    result = audio.waveform_peaks(silent, buckets=32)
    assert result["has_audio"] is False
    assert "no audio track" in result["note"]
    assert audio.waveform_peaks(str(tmp_path / "nope.mp4"))[
        "has_audio"] is False


@pytest.mark.skipif(not (FFMPEG and FFPROBE),
                    reason="ffmpeg/ffprobe not available")
def test_mux_audio_stream_copy_truth(tmp_path):
    from amvfx import audio, io_utils
    source = _make_clip(tmp_path / "src.mp4", audio=True)
    silent = _make_clip(tmp_path / "render.mp4", audio=False)
    result = audio.mux_audio(silent, source)
    assert result["ok"] is True
    assert result["mode"] == "copy"
    assert "bit-identical" in result["note"]
    assert io_utils.probe_video_fidelity(silent)["has_audio"]
    # Failed mux leaves the silent movie untouched + named.
    result = audio.mux_audio(silent, str(tmp_path / "nope.mp4"))
    assert result["ok"] is False and result["mode"] == "none"


@pytest.mark.skipif(not (FFMPEG and FFPROBE),
                    reason="ffmpeg/ffprobe not available")
def test_job_audio_source_and_carry(tmp_path):
    from amvfx import audio
    job = tmp_path / "job"
    job.mkdir()
    source, note = audio.job_audio_source(str(job))
    assert source is None and "silent" in note
    _make_clip(job / "source.mp4", audio=True)
    source, note = audio.job_audio_source(str(job))
    assert source.endswith("source.mp4")
    render = _make_clip(tmp_path / "relit.mp4", audio=False)
    result = audio.carry_job_audio(render, str(job))
    assert result["ok"] is True and result["mode"] == "copy"


def test_waveform_api_route(tmp_path):
    from amvfx import desktop_api
    status, result = desktop_api.handle(
        "POST", "/api/audio/waveform",
        {"job_dir": str(tmp_path), "buckets": 64})
    assert status == 200
    assert result["has_audio"] is False
    assert "silent" in result["note"]


def test_player_waveform_volume_ui():
    for pre in ("gen", "rel"):
        assert f'id="{pre}-waveform"' in HTML
        assert f'id="{pre}-volume"' in HTML
        assert f'id="{pre}-mute"' in HTML
    assert "/api/audio/waveform" in JS
    assert "loadWaveform" in JS and "drawWaveform" in JS
    assert "setVolume" in JS and "amvfx-volume" in JS
    # Timeline audio lane + click seek.
    assert "rel-timeline-waveform" in JS
    assert "loadTimelineWaveform" in JS
    assert "sync reference" in JS


# ---- CC soft clip + gamut + HDR notes ---------------------------

def test_soft_clip_curve():
    from amvfx import effects
    x = np.array([0.0, 0.5, 0.8, 0.9, 1.0], np.float32)
    out = effects.soft_clip_values(x, 0.7, 0.8, 0.15,
                                   "highlights")
    # Identity at/below the knee, compressed above, monotonic,
    # never reaching the rail.
    assert out[0] == 0.0 and out[1] == pytest.approx(0.5)
    assert out[2] == pytest.approx(0.8)
    assert 0.8 < out[3] < 0.9
    assert out[3] < out[4] < 1.0
    assert effects.soft_clip_values(x, 0.0)[4] == 1.0
    shadows = effects.soft_clip_values(
        np.array([0.0, 0.15, 0.5], np.float32), 0.7, 0.8, 0.15,
        "shadows")
    assert 0.0 < shadows[0] < 0.15
    assert shadows[1] == pytest.approx(0.15)
    # Through the stack as a layer, and LUT-bakeable (colour-only).
    img = np.full((4, 4, 3), 0.95, np.float32)
    graded, _ = effects.apply_stack(img, [{
        "effect_id": "colour.soft_clip",
        "params": {"strength": 0.8}}])
    assert graded.max() < 0.95
    assert "colour.soft_clip" in effects.COLOUR_ONLY_IDS
    assert effects.stack_colour_only_problems([{
        "effect_id": "colour.soft_clip",
        "params": {"strength": 0.8}}]) == []


def test_gamut_scope_measurement():
    from amvfx import effects
    red = np.zeros((10, 20, 3), np.float32)
    red[..., 0] = 1.0
    scopes = effects.scopes(red)
    assert scopes["gamut"]["edge_pct"] == 100.0
    assert scopes["gamut"]["per_channel_pct"] == [100.0] * 3
    assert sum(scopes["gamut"]["density"]) > 0
    grey = np.full((10, 20, 3), 0.5, np.float32)
    assert effects.scopes(grey)["gamut"]["edge_pct"] == 0.0
    white = np.ones((10, 20, 3), np.float32)
    # Plain white is clipping, not gamut-edge hue shift.
    assert effects.scopes(white)["gamut"]["edge_pct"] == 0.0


def test_hdr_gamut_ui_and_counts():
    from amvfx import effects
    assert len(effects._EFFECTS) == 62
    assert sum(len(e["params"]) for e in effects._EFFECTS) == 342
    assert 'value="gamut">Gamut warning' in HTML
    assert 'id="cc-hdr-notes"' in HTML
    assert "Soft clip (HDR roll-off)" in HTML
    assert "62 compound effects" in HTML
    assert "342 typed" in HTML
    assert "clippingText(scopes.clipping, scopes.gamut)" in JS


def test_wide_gamut_probe_fields():
    from amvfx import io_utils
    info = io_utils.probe_video_fidelity("/nonexistent.mp4")
    assert info["wide_gamut"] is False
    assert "color_primaries" in info


# ---- Relight volumetric cones + light linking -------------------

def _scene():
    src = np.full((40, 60, 3), 0.4, np.float32)
    alpha = np.zeros((40, 60), np.float32)
    alpha[10:30, 20:40] = 1.0
    passes = {"alpha": alpha,
              "depth": np.full((40, 60), 0.5, np.float32)}
    return src, passes


def test_light_link_cleaning():
    from amvfx import relight
    s = relight.RelightSettings.from_dict(
        {"lights": [{"name": "key", "link": "subject"},
                    {"name": "fill", "link": "sideways"}]})
    assert s.light("key").link == "subject"
    assert s.light("fill").link == "both"
    assert any("link" in a for a in s.adjustments)
    # Round-trips through to_dict (presets/render record).
    again = relight.RelightSettings.from_dict(s.to_dict())
    assert again.light("key").link == "subject"


def test_subject_link_leaves_background_plate():
    from amvfx import relight
    src, passes = _scene()
    s = relight.RelightSettings.from_dict({"lights": [
        {"name": "key", "link": "subject", "intensity": 3.0},
        {"name": "fill", "enabled": False},
        {"name": "rim", "enabled": False},
        {"name": "back", "enabled": False}]})
    out = relight.relight_frame(src, passes, s)
    # Background corners are the untouched plate.
    assert np.abs(out[:5, :5] - 0.4).max() < 0.02
    # Subject is lit differently from the plate.
    assert np.abs(out[15:25, 25:35] - 0.4).max() > 0.05


def test_background_link_washes_plate_not_subject():
    from amvfx import relight
    src, passes = _scene()
    base = relight.RelightSettings.from_dict({"lights": [
        {"name": "key", "enabled": False},
        {"name": "fill", "enabled": False},
        {"name": "rim", "enabled": False},
        {"name": "back", "enabled": False}],
        "ambient_intensity": 0.0})
    linked = relight.RelightSettings.from_dict({"lights": [
        {"name": "key", "link": "background", "intensity": 2.5,
         "color": "#ff4422"},
        {"name": "fill", "enabled": False},
        {"name": "rim", "enabled": False},
        {"name": "back", "enabled": False}],
        "ambient_intensity": 0.0})
    out_base = relight.relight_frame(src, passes, base)
    out = relight.relight_frame(src, passes, linked)
    # Background washed toward the light colour...
    assert np.abs(out[:8, :8] - out_base[:8, :8]).max() > 0.03
    # ...subject centre unchanged by the background light.
    assert np.abs(out[18:22, 28:32]
                  - out_base[18:22, 28:32]).max() < 0.01


def test_link_without_alpha_named_fallback():
    from amvfx import relight
    src, _ = _scene()
    s = relight.RelightSettings.from_dict(
        {"lights": [{"name": "key", "link": "subject"}]})
    _out, comp = relight.relight_frame(
        src, {"depth": np.full((40, 60), 0.5, np.float32)}, s,
        return_components=True)
    assert any("no alpha pass" in note
               for note in comp["derived"])


def test_volumetric_cone_visible_and_gated():
    from amvfx import relight
    src, passes = _scene()
    off = relight.RelightSettings()
    on = relight.RelightSettings.from_dict(
        {"volumetric_cone_strength": 1.0})
    out_off = relight.relight_frame(src, passes, off)
    out_on, comp = relight.relight_frame(
        src, passes, on, return_components=True)
    assert comp["volumetric_cone"] is not None
    assert comp["volumetric_cone"].max() > 0.2
    assert np.abs(out_on - out_off).max() > 0.03
    # Cone map: brighter on-axis than far off-axis, and a
    # background-linked cone does not land on the subject.
    light = relight.Light("key", True, 270, 45, 2.2, 2.5,
                          "#ffffff", 1.6, 0.35)
    cone = relight.volumetric_cone_map(
        on, light, passes["depth"], alpha=passes["alpha"])
    assert cone.max() > cone[0, -1]
    bg_light = relight.Light("key", True, 270, 45, 2.2, 2.5,
                             "#ffffff", 1.6, 0.35, link="background")
    cone_bg = relight.volumetric_cone_map(
        on, bg_light, passes["depth"], alpha=passes["alpha"])
    assert cone_bg[15:25, 25:35].max() == 0.0
    # Strength 0 = no cone (legacy byte-identical path).
    assert relight.volumetric_cone_map(
        off, light, passes["depth"]) is None


def test_cone_and_link_ui():
    assert 'id="rel-cone"' in HTML
    assert "volumetric_cone_strength" in JS
    assert "rel-le-link" in JS
    assert "Subject only" in JS and "Background only" in JS
    assert "Volumetric light cone" in JS  # palette action


def test_walls_and_forced_colors():
    tail = CSS[CSS.rindex("Bundle 18"):]
    assert ".audio-wave" in tail
    assert ".volume-control" in tail
    assert "#rel-timeline-waveform" in tail
    assert ".cc-hdr-notes" in tail
    assert "forced-colors: active" in tail
    assert "flex-wrap:wrap" in tail
