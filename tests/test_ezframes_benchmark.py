"""EZFrames benchmark (John 2026-12-15): held-frame reuse in every
profile, Suggest Settings, System Check."""
import numpy as np

from amvfx import speed, suggest, system_check
from amvfx.pipeline import generate


def _held_frames(n=6):
    frame = np.full((16, 16, 3), 0.2, dtype=np.float32)
    frame[:, :8] = (0.1, 0.8, 0.1)
    other = frame.copy()
    other[:, 8:] = 0.9
    return [frame.copy(), frame.copy(), frame.copy(),
            other.copy(), other.copy(), frame.copy()][:n]


def test_hold_thresholds_per_profile():
    assert speed.resolve("quality")["hold_threshold"] == 0.0
    assert speed.resolve("balanced")["hold_threshold"] == 0.0005
    assert speed.resolve("speed")["hold_threshold"] == 0.001
    assert speed.resolve("ultra")["hold_threshold"] == 0.002


def test_balanced_and_quality_reuse_held_frames():
    for profile in ("balanced", "quality", "speed"):
        out, provenance = generate(
            _held_frames(), profile="lite", passes=["alpha"],
            alpha_backend="chroma", speed_profile=profile)
        assert len(out) == 6
        # frames 2,3 hold frame 1; frame 5 holds frame 4
        assert provenance["hold_frame_reuse"]["alpha"].startswith(
            "3/6"), profile
        assert "3/6 held frames" in provenance["hold_frames"]


def test_moving_frames_never_reused():
    frames = []
    for i in range(4):
        f = np.full((16, 16, 3), 0.1 + 0.2 * i, dtype=np.float32)
        f[:, :8] = (0.1, 0.8, 0.1)
        frames.append(f)
    _, provenance = generate(
        frames, profile="lite", passes=["alpha"],
        alpha_backend="chroma", speed_profile="ultra")
    assert "hold_frame_reuse" not in provenance


def test_suggest_reads_holds_and_size():
    stats = suggest.analyse_frames(_held_frames())
    assert stats["hold_ratio"] == 0.6
    # Hold-heavy short clip can afford Quality.
    s = suggest.suggest(120, 1920, 1080, hold_ratio=0.6, gpu=True)
    assert s["speed_profile"] == "quality"
    assert "held frames are reused" in s["reason"]
    # Long CPU job -> Ultra.
    s = suggest.suggest(5000, 3840, 2160, hold_ratio=0.0,
                        gpu=False)
    assert s["speed_profile"] == "ultra"
    # Long GPU job -> Speed.
    s = suggest.suggest(5000, 3840, 2160, hold_ratio=0.0, gpu=True)
    assert s["speed_profile"] == "speed"


def test_system_check_rows_and_fixes():
    report = system_check.system_check()
    names = [r["name"] for r in report["rows"]]
    assert "Python" in names and "FFmpeg" in names
    assert "Disk free" in names
    for r in report["rows"]:
        assert r["status"] in ("ok", "warn", "error")
        if r["status"] != "ok":
            assert r["fix"] or r["name"] == "Disk free"


def test_desktop_wires_suggestion_and_system_check():
    app_js = open("desktop/renderer/app.js").read()
    index = open("desktop/renderer/index.html").read()
    api = open("amvfx/desktop_api.py").read()
    assert "Suggested: " in app_js
    assert 'id="system-check"' in index
    assert "/api/system-check" in api and "/api/system-check" in app_js
