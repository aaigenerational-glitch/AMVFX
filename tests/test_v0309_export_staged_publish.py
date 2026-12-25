"""v0.313.0: production-ready audit — export-pieces staged publish.

Audit defect: re-export wrote pieces in place into the reused
destination and replaced manifest.json only at the end, so a
cancel/failure left the previous manifest describing a
half-overwritten mix, and mode/group switches leaked stale
exclusive outputs. Pieces now render into a hidden staging
folder and swap in only when complete. Also: Workspace/Timeline
last_section restore (settings enum predated both sections),
Generate EXR label named Relight's folder, and legacy
export_png/export_mp4 string-truthiness.
"""
import hashlib
import json
import os
import re
import threading

import numpy as np
import pytest

from amvfx import export_pieces, io_utils, output_module, settings
from amvfx import timeline

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


@pytest.fixture()
def tl(tmp_path):
    job = tmp_path / "job"
    job.mkdir()
    passes = ["source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao"]
    for name in passes:
        folder = job / name
        folder.mkdir()
        for i in range(3):
            img = np.full((24, 32, 3), 0.4, np.float32)
            img[..., 0] = 0.3 + i * 0.05
            if name == "alpha":
                img[:] = 0.0
                img[6:20, 10:22] = 1.0
            io_utils.save_png(
                str(folder / f"frame_{i + 1:04d}.png"), img)
    (job / "manifest.json").write_text(json.dumps({
        "frames": 3, "fps": 24, "resolution": [32, 24],
        "passes": passes, "scene_cuts": [], "warnings": []}))
    return timeline.build_timeline(str(job))


def _snapshot(out):
    snap = {}
    for base, _dirs, files in os.walk(out):
        for fn in files:
            path = os.path.join(base, fn)
            rel = os.path.relpath(path, out)
            snap[rel] = hashlib.sha256(
                open(path, "rb").read()).hexdigest()
    return snap


def test_cancelled_reexport_leaves_previous_export_intact(tl, tmp_path):
    out = str(tmp_path / "pieces")
    export_pieces.export_pieces(tl, out, groups=["composite"])
    (tmp_path / "pieces" / "keep.txt").write_text("user file")
    before = _snapshot(out)
    cancel = threading.Event()

    def progress(done, total):
        cancel.set()

    with pytest.raises(Exception, match="untouched"):
        export_pieces.export_pieces(
            tl, out, groups=["composite", "passes"],
            output_mode="video", progress=progress,
            cancel_event=cancel)
    assert _snapshot(out) == before
    assert not [n for n in os.listdir(out)
                if n.startswith(".amvfx-pieces-staging-")]


def test_mode_and_group_switch_remove_stale_pieces(tl, tmp_path):
    out = str(tmp_path / "pieces")
    export_pieces.export_pieces(
        tl, out, groups=["composite", "passes"])
    assert os.path.isdir(os.path.join(out, "pass-alpha"))
    (tmp_path / "pieces" / "keep.txt").write_text("user file")
    report = export_pieces.export_pieces(
        tl, out, groups=["composite"], output_mode="video")
    assert report["out_dir"] == out
    assert os.path.isfile(os.path.join(out, "composite.mp4"))
    assert not os.path.exists(os.path.join(out, "composite"))
    assert not os.path.exists(os.path.join(out, "pass-alpha"))
    assert open(os.path.join(out, "keep.txt")).read() == "user file"
    manifest = json.loads(open(os.path.join(
        out, "manifest.json")).read())
    assert [p["id"] for p in manifest["pieces"]] == ["composite"]
    assert manifest["output_mode"] == "video"
    export_pieces.export_pieces(tl, out, groups=["composite"])
    assert os.path.isdir(os.path.join(out, "composite"))
    assert not os.path.exists(os.path.join(out, "composite.mp4"))


def test_legacy_export_flags_reject_string_false():
    for kw in ({"export_png": "false"}, {"export_mp4": "false"},
               {"export_exr": "false"}, {"exr_companion": "false"}):
        with pytest.raises(ValueError, match="must be true or false"):
            output_module.resolve("clip.mp4", **kw)


def test_version_coherence():
    assert _read("VERSION").strip() == "0.318.0"
