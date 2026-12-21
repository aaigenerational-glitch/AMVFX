"""John 2026-12-20: preset clicks stuck on first preset; live
preview slow while dragging the key light."""
import json
import os

import numpy as np

from amvfx import io_utils, relight
from amvfx.desktop_api import relight_frame_preview

APP_JS = os.path.join(os.path.dirname(__file__), "..", "desktop",
                      "renderer", "app.js")


def _job(tmp_path, h=90, w=160):
    job = tmp_path / "job"
    rng = np.random.default_rng(3)
    for name in relight.PASS_NAMES:
        d = job / name
        d.mkdir(parents=True)
        shape = (h, w, 3) if name in ("source", "normal",
                                      "basecolor") else (h, w)
        io_utils.save_png(str(d / "frame_0000.png"),
                          rng.random(shape, dtype=np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"frames": 1, "fps": 24, "passes": list(relight.PASS_NAMES)}))
    return str(job)


def test_sequential_presets_render_different_images(tmp_path):
    job = _job(tmp_path)
    seen = []
    for preset in ("sunset", "golden_hour", "horror_red"):
        r = relight_frame_preview({"job_dir": job, "frame": 0,
                                   "preset": preset})
        img = io_utils.load_image(r["path"]) \
            if hasattr(io_utils, "load_image") else None
        if img is None:
            import cv2
            img = cv2.imread(r["path"]).astype(np.float32)
        seen.append(img.copy())
    assert not np.allclose(seen[0], seen[1])
    assert not np.allclose(seen[1], seen[2])


def test_result_image_url_is_cache_busted():
    src = open(APP_JS).read()
    assert 'fileUrl(r.first_frame)) + "&t=" + Date.now()' in src
    assert "applyPresetToSliders(preset)" in src


def test_preview_downscales_and_caches(tmp_path):
    job = _job(tmp_path, h=540, w=960)
    r1 = relight_frame_preview({"job_dir": job, "frame": 0,
                                "preview_width": 480,
                                "settings": {}})
    assert r1["preview_width"] == 480
    assert r1["preview_scale"] < 1.0
    assert "elapsed_ms" in r1
    r2 = relight_frame_preview({"job_dir": job, "frame": 0,
                                "preview_width": 480,
                                "settings": {"key": {"azimuth": 90}}})
    assert r2["preview_width"] == 480


def test_drag_uses_smaller_preview_and_release_full():
    src = open(APP_JS).read()
    # Bundle 24: width comes from the proxy-quality setting;
    # dragging still caps smaller than the chosen width and
    # release re-renders at that width (liveRelight on
    # pointerup). Balanced drags at 480, Full drags at 720.
    assert "preview_width: previewWidthFor(relLightDragging)" in src
    assert 'return q === "full" ? 720 : 480' in src
    assert "setTimeout(liveRelight, 20)" in src
