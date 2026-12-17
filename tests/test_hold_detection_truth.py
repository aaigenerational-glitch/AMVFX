"""Hold-detection truth (anchor bundle 2026-12-16): the sparse
channel-averaged signature froze small unsampled motion and
equal-mean colour swaps; Suggest sampled spaced frames so an
on-twos clip measured 0% holds."""
import numpy as np

from amvfx import speed, suggest
from amvfx.pipeline import generate


def _gen(frames, profile="balanced", passes=("alpha", "source")):
    return generate(frames, profile="lite", passes=list(passes),
                    alpha_backend="chroma", speed_profile=profile)


def test_small_unsampled_motion_breaks_hold():
    base = np.full((64, 64, 3), 0.5, dtype=np.float32)
    moved = base.copy()
    moved[3:7, 3:20] = 0.0  # a mouth: no row on the old ::8 grid
    _, prov = _gen([base, moved])
    assert "hold_frames" not in prov


def test_equal_mean_colour_swap_breaks_hold():
    a = np.zeros((32, 32, 3), dtype=np.float32)
    a[:] = (0.9, 0.1, 0.2)
    b = np.zeros((32, 32, 3), dtype=np.float32)
    b[:] = (0.1, 0.9, 0.2)  # same channel mean, different colour
    _, prov = _gen([a, b], profile="ultra")
    assert "hold_frames" not in prov


def test_grain_level_difference_still_holds():
    base = np.full((32, 32, 3), 0.5, dtype=np.float32)
    grainy = base + 0.0004  # under balanced mean threshold
    _, prov = _gen([base, grainy])
    assert prov["hold_frame_reuse"]["alpha"].startswith("1/2")
    # ...but Quality is exact-only.
    _, prov = _gen([base, grainy], profile="quality")
    assert "hold_frames" not in prov


def test_slow_drift_cannot_chain_holds():
    # Each step is under the balanced threshold vs its neighbour,
    # but the anchor comparison must break the chain once the
    # cumulative drift passes it.
    frames = [np.full((16, 16, 3), 0.5 + 0.0004 * i,
                      dtype=np.float32) for i in range(4)]
    _, prov = _gen(frames)
    # Frame 1 holds the anchor; frame 2 is 0.0008 from the anchor
    # (chain broken, becomes the new anchor); frame 3 holds it.
    # Neighbour-chaining would have held all three.
    assert prov["hold_frames"].startswith("2/4")


def test_chroma_held_source_is_own_frame_despilled():
    base = np.zeros((32, 32, 3), dtype=np.float32)
    base[:] = (0.1, 0.8, 0.1)
    base[8:24, 8:24] = (0.8, 0.2, 0.2)
    held = base + 0.0004
    out, prov = _gen([base, held])
    assert "hold_frames" in prov
    # Source pass of the held frame is its own despill, not a copy
    # of the anchor's.
    assert not np.array_equal(out[0]["source"], out[1]["source"])
    assert np.allclose(out[1]["source"][0, 0],
                       out[0]["source"][0, 0], atol=0.01)


def test_is_held_metric_guards():
    a = np.full((100, 100, 3), 0.5, dtype=np.float32)
    assert speed.is_held(a, a.copy(), 0.0)
    assert not speed.is_held(a, a + 0.001, 0.0)
    # One strongly changed pixel in 10k breaks balanced (guard).
    b = a.copy()
    b[50, 50] = 0.0
    assert not speed.is_held(a, b, 0.0005)
    # Shape change is never a hold.
    assert not speed.is_held(a, a[:50], 0.002)
    assert speed.frame_diff_stats(a, a[:50]) is None


def test_suggest_measures_consecutive_holds(tmp_path):
    import cv2
    path = str(tmp_path / "twos.mp4")
    writer = cv2.VideoWriter(
        path, cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    for i in range(240):  # animated on twos
        writer.write(np.full((64, 64, 3), (i // 2 * 37) % 255,
                             dtype=np.uint8))
    writer.release()
    out = suggest.suggest_for_clip(path, 240, 64, 64, gpu=True)
    assert out is not None
    assert out["hold_ratio"] >= 0.4, out
    assert out["sampled"] <= 32


def test_suggest_sanitises_inputs():
    s = suggest.suggest(float("inf"), -5, "x",
                        hold_ratio=float("nan"), gpu=True)
    assert s["hold_ratio"] == 0.0
    assert s["speed_profile"] in ("ultra", "speed", "balanced",
                                  "quality")
    s = suggest.suggest(120, 1920, 1080, hold_ratio=7.5, gpu=True)
    assert s["hold_ratio"] == 1.0
    assert "100% held" in s["reason"]


def test_estimate_seconds_uses_hold_ratio():
    full = speed.estimate_seconds(240, 1920, 1080, ["alpha"],
                                  gpu=True)
    held = speed.estimate_seconds(240, 1920, 1080, ["alpha"],
                                  gpu=True, hold_ratio=0.5)
    assert held < full
    assert speed.estimate_seconds(
        240, 1920, 1080, ["alpha"], gpu=True,
        hold_ratio=float("nan")) == full


def test_preflight_suggestion_video_only(tmp_path):
    import cv2
    from amvfx import preflight
    img = str(tmp_path / "still.png")
    cv2.imwrite(img, np.full((32, 32, 3), 128, dtype=np.uint8))
    report = preflight.check_generate(
        img, str(tmp_path / "out"), profile="lite",
        passes=["alpha"])
    assert report["info"]["suggestion"] is None
