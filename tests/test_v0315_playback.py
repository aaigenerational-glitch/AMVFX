"""v0.315.0 preview playback: proxy backend + transport truth.

Pins: cached labelled H.264 proxy with audio carried, partial
builds never served, cancel deletes the partial, job sequence
proxy, named no-ffmpeg fallback, single-media preview (the
duplicated-band bug: hidden video + still stacked), loop/speed/
step/scrub transport, frame-accurate seek.
"""
import json
import os
import shutil
import subprocess
import threading

import numpy as np
import pytest

from amvfx import desktop_api as api
from amvfx import io_utils, playback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path


def make_clip(tmp_path, audio=True, frames=24, fps=24):
    exe = shutil.which("ffmpeg")
    if not exe:
        pytest.skip("ffmpeg not available")
    clip = tmp_path / "clip.mp4"
    cmd = [exe, "-v", "error", "-y",
           "-f", "lavfi", "-i",
           f"testsrc=size=320x180:rate={fps}:duration={frames/fps}"]
    if audio:
        cmd += ["-f", "lavfi", "-i",
                f"sine=frequency=440:duration={frames/fps}",
                "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip)]
    subprocess.run(cmd, check=True, capture_output=True)
    return clip


def test_proxy_builds_with_audio_and_caches(user_dir, tmp_path):
    clip = make_clip(tmp_path, audio=True)
    status = playback.proxy_status(path=str(clip))
    assert status["needs_build"] is True
    assert status["has_audio"] is True
    built = playback.build_proxy(path=str(clip))
    assert built["needs_build"] is False
    assert built["has_audio"] is True
    assert "proxy" in built["label"].lower()
    assert "original" in built["label"]
    assert os.path.isfile(built["proxy_path"])
    assert built["width"] == 320 and built["height"] == 180
    again = playback.proxy_status(path=str(clip))
    assert again["cached"] is True
    assert again["proxy_path"] == built["proxy_path"]


def test_proxy_silent_clip_named(user_dir, tmp_path):
    clip = make_clip(tmp_path, audio=False)
    built = playback.build_proxy(path=str(clip))
    assert built["has_audio"] is False
    assert "silent" in built["label"]


def test_proxy_job_sequence(user_dir, tmp_path):
    job = tmp_path / "job1"
    (job / "source").mkdir(parents=True)
    for i in range(12):
        io_utils.save_png(
            str(job / "source" / f"frame_{i:04d}.png"),
            np.full((36, 64, 3), i / 12, np.float32))
    (job / "manifest.json").write_text(json.dumps(
        {"passes": ["source"], "frames": 12, "fps": 12,
         "exports": {"output_mode": "sequence",
                     "image_format": "png"}}))
    built = playback.build_proxy(job_dir=str(job))
    assert built["kind"] == "job" and built["frames"] == 12
    assert built["has_audio"] is False  # sequence job, no movie
    assert os.path.isfile(built["proxy_path"])


def test_proxy_cancel_deletes_partial(user_dir, tmp_path,
                                      monkeypatch):
    clip = make_clip(tmp_path, audio=True, frames=240)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Exception) as exc:
        playback.build_proxy(path=str(clip), cancel_event=cancel)
    assert "cancel" in str(exc.value).lower()
    leftovers = [n for n in os.listdir(playback.proxy_dir())
                 if n.endswith(".mp4")]
    assert leftovers == []
    assert playback.proxy_status(path=str(clip))["needs_build"]


def test_proxy_validation_and_named_errors(user_dir, tmp_path):
    with pytest.raises(ValueError):
        playback.proxy_status()
    with pytest.raises(ValueError):
        playback.proxy_status(path="/nope.mp4", job_dir="/nope")
    with pytest.raises(ValueError):
        playback.proxy_status(path=str(tmp_path / "x.mp4"),
                              max_width=123)
    img = tmp_path / "still.png"
    io_utils.save_png(str(img), np.zeros((8, 8, 3), np.float32))
    with pytest.raises(ValueError, match="still"):
        playback.proxy_status(path=str(img))


def test_proxy_no_ffmpeg_named(user_dir, tmp_path, monkeypatch):
    clip = make_clip(tmp_path)
    monkeypatch.setattr("amvfx.ffmpeg_tools.find_ffmpeg",
                        lambda app_dir=None: None)
    with pytest.raises(RuntimeError, match="frame-stepping"):
        playback.build_proxy(path=str(clip))


def test_proxy_api_and_job_kind(user_dir, tmp_path):
    clip = make_clip(tmp_path)
    code, r = api.handle("POST", "/api/playback/proxy",
                         {"path": str(clip)})
    assert code == 200 and r["needs_build"] is True
    assert "playback-proxy" in api.JOB_KINDS
    assert "playback-proxy" in api.CANCELLABLE_KINDS


def test_renderer_single_media_and_transport():
    app = read("desktop", "renderer", "app.js")
    css = read("desktop", "renderer", "styles.css")
    # Duplicated-band root cause pinned shut both ways: one media
    # element rendered, and [hidden] beats display:block.
    assert ".preview-media[hidden]{display:none !important}" in css
    assert "videoOk" not in app
    assert 'id="preview-video"' in app
    assert "proxyReady()" in app
    # Transport: play/pause/step/scrub/loop/speed/timecode.
    for needle in ('data-action="play-toggle"',
                   'data-action="play-loop"',
                   'data-bind="play-speed"',
                   "data-transport-range", "timecode(S.frame)",
                   "requestAnimationFrame(playbackTick)",
                   "(S.frame + 0.5) / (currentFps()",
                   'id="preview-audio"',
                   "Building playback proxy",
                   "frame-stepping stills"):
        assert needle in app, needle
    # Studio previews are not overwritten by the source frame.
    assert '$$("[data-source-frame]")' in app
    # Aspect-hugging stage: no squeeze, handles stay over image.
    assert "--ar:" in app and "100cqh * var(--ar" in css
