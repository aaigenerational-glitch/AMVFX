"""Speed vs quality + heartbeat progress (John, 2026-12-13).

Alpha 1024 on GPU sat at 28% for one long frame. Now: Speed /
Balanced / Quality profiles with per-pass overrides, balanced does
not force 1024, effective settings in manifest + resume
fingerprint, heartbeat progress inside a single frame, preflight
time estimates per profile.

Run: python tests/test_speed_quality_truth.py
"""
import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import pipeline, speed  # noqa: E402


def test_resolve_profiles_and_overrides():
    assert speed.resolve("speed")["alpha_size"] == 512
    bal = speed.resolve("balanced")
    assert bal["alpha_size"] == 512 and not bal["alpha_quality"]
    assert speed.resolve("quality")["alpha_size"] == 1024
    # Per-pass override beats profile; legacy force still works.
    assert speed.resolve("quality", alpha_size=512)["alpha_size"] == 512
    # Fast profile beats a stale legacy checkbox (John 2026-12-15:
    # fastest chosen, alpha 1024 ran anyway); explicit size wins.
    assert speed.resolve("speed", alpha_quality=True)["alpha_size"] == 512
    assert speed.resolve("speed", alpha_size=1024)["alpha_size"] == 1024
    assert speed.resolve("quality", alpha_quality=False)["alpha_size"] == 512
    assert speed.resolve("speed", marigold_steps=9)["marigold_steps"] == 9
    for bad in (lambda: speed.resolve("turbo"),
                lambda: speed.resolve("speed", alpha_size=768),
                lambda: speed.resolve("speed", encode_preset="ludicrous")):
        try:
            bad()
            raise AssertionError("should raise")
        except ValueError:
            pass
    # Estimates order speed < balanced < quality.
    est = [speed.estimate_seconds(100, 1920, 1080,
                                  ["alpha", "depth"], speed_profile=p,
                                  gpu=True)
           for p in ("speed", "balanced", "quality")]
    assert est[0] < est[1] < est[2], est
    print("PASS test_resolve_profiles_and_overrides")


def test_heartbeat_inside_one_slow_frame():
    # Stub alpha backend that sleeps: progress must keep arriving.
    import amvfx.backends as backends

    class SlowAlpha:
        device_info = {"provider": "CPUExecutionProvider"}

        def __init__(self, quality=False, device="auto", size=0):
            pass

        def alpha(self, frame):
            time.sleep(4.5)
            return np.ones(frame.shape[:2], np.float32)

    real = backends.BiRefNetOnnx
    backends.BiRefNetOnnx = SlowAlpha
    events = []
    try:
        frames = [np.zeros((32, 32, 3), np.float32)]
        pipeline.generate(
            frames, profile="lite", passes=["alpha"],
            progress=lambda m, f=None: events.append((m, f)))
    finally:
        backends.BiRefNetOnnx = real
    heartbeats = [m for m, _ in events if "still working" in m]
    assert len(heartbeats) >= 2, events
    fracs = [f for _, f in events if f is not None]
    assert fracs == sorted(fracs), fracs
    print("PASS test_heartbeat_inside_one_slow_frame")


def test_manifest_and_fingerprint_record_speed():
    with tempfile.TemporaryDirectory() as tmp:
        from amvfx import io_utils
        img = os.path.join(tmp, "in.png")
        io_utils.save_png(img, np.zeros((16, 16, 3), np.float32))
        out = os.path.join(tmp, "out")
        manifest = pipeline.run(
            img, out, profile="lite", passes=["source"],
            speed_profile="speed", alpha_size=512)
        assert manifest["speed"]["speed_profile"] == "speed"
        assert manifest["speed"]["alpha_size"] == 512
        # source-only: alpha size cannot affect output, so the
        # resume fingerprint canonicalises it away (batch A)
        assert manifest["request"]["speed"]["alpha_size"] is None
        # Same settings resume; changed profile regenerates.
        again = pipeline.run(
            img, out, profile="lite", passes=["source"],
            speed_profile="speed", alpha_size=512)
        assert again.get("resumed") or again["speed"][
            "speed_profile"] == "speed"
        # Source-only: speed profile cannot affect pixels, so a
        # profile change resumes instead of regenerating (batch A).
        changed = pipeline.run(
            img, out, profile="lite", passes=["source"],
            speed_profile="quality")
        assert changed.get("resumed")
    print("PASS test_manifest_and_fingerprint_record_speed")


if __name__ == "__main__":
    test_resolve_profiles_and_overrides()
    test_heartbeat_inside_one_slow_frame()
    test_manifest_and_fingerprint_record_speed()
    print("all speed/quality truth tests passed")
