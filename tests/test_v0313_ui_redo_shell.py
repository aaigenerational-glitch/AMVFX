"""UI redo Step 2 (v0.313.0): API gaps G1-G6 + new shell structure.

Pins the design contract in docs/UI_REDO_MBL_2026-12-25.md:
clip-frame preview truth, job-info, pass catalogue, timeline
composite frame, settings enums/bounds, format-aware save dialog,
and the shell anatomy (8 tabs, chain only in Color/Relight, rail
floors, identity tokens, starter chain ids, vendored libs offline).
"""
import json
import os
import re

import numpy as np
import pytest

from amvfx import desktop_api as api
from amvfx import io_utils, settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENDERER = os.path.join(ROOT, "desktop", "renderer")


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path


def make_job(tmp_path, passes=("source", "alpha"), frames=3):
    job = tmp_path / "job1"
    for name in passes:
        folder = job / name
        folder.mkdir(parents=True)
        for i in range(frames):
            arr = np.full((20, 30, 3), 0.4, np.float32) \
                if name == "source" else np.ones((20, 30), np.float32)
            io_utils.save_png(str(folder / f"frame_{i:04d}.png"), arr)
    (job / "manifest.json").write_text(json.dumps({
        "passes": list(passes) + ["depth"], "frames": frames,
        "fps": 24, "exports": {"output_mode": "sequence",
                               "image_format": "png"},
        "scene_cuts": [1]}))
    return job


# ---- G1 clip-frame -------------------------------------------------
def test_clip_frame_image(user_dir, tmp_path):
    img = tmp_path / "still.png"
    io_utils.save_png(str(img), np.full((40, 80, 3), 0.5, np.float32))
    code, r = api.handle("POST", "/api/clip-frame",
                         {"path": str(img), "frame": 3})
    assert code == 200
    assert r["kind"] == "image" and r["frame"] == 0
    assert r["requested_frame"] == 3 and r["frame_count"] == 1
    assert (r["width"], r["height"]) == (80, 40)
    assert os.path.isfile(r["frame_path"])
    assert any("still image" in w for w in r["warnings"])
    # Cached second call serves the same digest file.
    code, r2 = api.handle("POST", "/api/clip-frame",
                          {"path": str(img), "frame": 3})
    assert code == 200 and r2["cached"] is True
    assert r2["frame_path"] == r["frame_path"]


def test_clip_frame_video_clamps_and_caches(user_dir, tmp_path):
    cv2 = pytest.importorskip("cv2")
    vid = tmp_path / "clip.mov"
    writer = cv2.VideoWriter(str(vid),
                             cv2.VideoWriter_fourcc(*"mp4v"),
                             12, (64, 48))
    for i in range(6):
        writer.write(np.full((48, 64, 3), i * 30, np.uint8))
    writer.release()
    code, r = api.handle("POST", "/api/clip-frame",
                         {"path": str(vid), "frame": 99,
                          "max_width": 160})
    assert code == 200, r
    assert r["kind"] == "video" and r["frame"] == 5
    assert r["frame_count"] == 6 and r["fps"] == 12.0
    assert any("outside" in w for w in r["warnings"])
    assert os.path.isfile(r["frame_path"])


def test_clip_frame_named_errors(user_dir, tmp_path):
    code, r = api.handle("POST", "/api/clip-frame",
                         {"path": str(tmp_path)})
    assert code == 400 and "folder" in r["error"]
    code, r = api.handle("POST", "/api/clip-frame",
                         {"path": str(tmp_path / "nope.mov")})
    assert code == 400 and "not found" in r["error"]
    bad = tmp_path / "clip.xyz"
    bad.write_bytes(b"nope")
    code, r = api.handle("POST", "/api/clip-frame", {"path": str(bad)})
    assert code == 400 and "unsupported clip type" in r["error"]
    code, r = api.handle("POST", "/api/clip-frame", {})
    assert code == 400 and "path" in r["error"]
    img = tmp_path / "a.png"
    io_utils.save_png(str(img), np.zeros((4, 4, 3), np.float32))
    code, r = api.handle("POST", "/api/clip-frame",
                         {"path": str(img), "max_width": 40})
    assert code == 400 and "160-3840" in r["error"]


def test_clip_frame_refuses_pass_folder(user_dir, tmp_path):
    job = make_job(tmp_path)
    code, r = api.handle(
        "POST", "/api/clip-frame",
        {"path": str(job / "source" / "frame_0000.png")})
    assert code == 400 and "pass frame" in r["error"]


# ---- G2 job-info / G3 catalogue ------------------------------------
def test_job_info(user_dir, tmp_path):
    job = make_job(tmp_path)
    code, r = api.handle("GET", "/api/job-info",
                         {"job_dir": str(job)})
    assert code == 200
    assert r["name"] == "job1"
    assert r["passes"] == ["source", "alpha"]
    assert "depth" in r["missing_passes"]
    assert r["frames"] == 3 and r["fps"] == 24.0
    assert r["output_mode"] == "sequence"
    assert r["scene_cuts"] == [1]
    assert any("depth" in w for w in r["warnings"])
    code, r = api.handle("GET", "/api/job-info",
                         {"job_dir": str(tmp_path / "nope")})
    assert code == 400


def test_pass_catalogue_matches_pipeline():
    from amvfx.pipeline import ALL_PASSES, LITE_PASSES
    catalogue = api.pass_catalogue()
    assert [p["id"] for p in catalogue] == ALL_PASSES
    for row in catalogue:
        assert row["label"] and row["description"]
        assert row["profile"] == (
            "lite" if row["id"] in LITE_PASSES else "gpu")
    assert "passes" in read("amvfx", "desktop_api.py")
    assert '"passes": pass_catalogue()' in read(
        "amvfx", "desktop_api.py")


# ---- G4 timeline frame ---------------------------------------------
def test_timeline_frame(user_dir, tmp_path):
    from amvfx import timeline as timeline_mod
    job = make_job(tmp_path)
    tl = timeline_mod.build_timeline(str(job))
    code, r = api.handle("POST", "/api/timeline/frame",
                         {"timeline": tl, "frame": 1})
    assert code == 200, r
    assert r["frame"] == 1 and r["frame_count"] == 3
    assert os.path.isfile(r["path"])
    code, r = api.handle("POST", "/api/timeline/frame",
                         {"timeline": tl, "frame": 99})
    assert code == 200 and r["frame"] == 2
    assert any("outside" in w for w in r["warnings"])
    code, r = api.handle("POST", "/api/timeline/frame",
                         {"timeline": "nope"})
    assert code == 400


# ---- G6 settings ----------------------------------------------------
def test_settings_new_sections_and_rail_bounds():
    cleaned = settings.validate_settings({
        "last_section": "export",
        "studio_layout": {"rail_left": 180, "rail_right": 999,
                          "cc_left": 200, "cc_right": 500}})
    assert cleaned["last_section"] == "export"
    # Rail floor 260 (R3): the old 180px squeeze is clamped up.
    assert cleaned["studio_layout"]["rail_left"] == 260
    assert cleaned["studio_layout"]["rail_right"] == 340
    assert cleaned["studio_layout"]["cc_left"] == 260
    assert cleaned["studio_layout"]["cc_right"] == 340
    for section in ("export", "library", "system"):
        cleaned = settings.validate_settings(
            {"last_section": section})
        assert cleaned["last_section"] == section


# ---- G5 save dialog -------------------------------------------------
def test_save_file_format_aware():
    main = read("desktop", "main.js")
    preload = read("desktop", "preload.js")
    assert "cleanSaveFilters" in main
    assert 'ipcMain.handle("save-file", async (e, defaultName, filters)' \
        in main
    assert "saveFile: (defaultName, filters)" in preload
    # Old one-arg call still gets the PNG dialog.
    assert 'extensions: ["png"]' in main


# ---- Shell structure ------------------------------------------------
def test_shell_tabs_and_no_timeline_strip_in_studios():
    app = read("desktop", "renderer", "app.js")
    for label in ("Generate", "Relight", "Stage", "Color",
                  "Timeline", "Export", "Library", "System"):
        assert f'"{label}"' in app
    # Chain strip exists exactly in Color + Relight views.
    assert app.count('class="chain-strip"') == 2
    # No lane strip outside Timeline: lanes markup only in viewTimeline.
    timeline_at = app.index("function viewTimeline")
    export_at = app.index("function viewExport")
    assert 'class="lane' not in app[:timeline_at]
    assert 'class="lane' not in app[export_at:]


def test_shell_identity_tokens_and_rail_floors():
    css = read("desktop", "renderer", "styles.css")
    for token in ("--bg:#16171B", "--accent:#FF2E63",
                  "--accent-text:#FF6B96", "--violet:#7B2FF7",
                  "--info:#08D9D6", "--warn:#FFD166",
                  "--rail-left:280px", "--rail-right:320px",
                  "--chain-h:152px", "--infobar-h:44px",
                  "--fs-body:14px"):
        assert token in css, token
    assert "writing-mode" not in css
    assert "min-width:260px" in css
    assert "min-width:300px" in css
    # No green theme / gradient walls: logo mark + checkerboard
    # + functional data gradients only (levels track, hue bar,
    # temperature/tint pad -- v0.317.0 colour controls;
    # + v0.321.0 indeterminate install shimmer).
    assert css.count("linear-gradient") <= 9


def test_shell_preview_truth_and_starter():
    app = read("desktop", "renderer", "app.js")
    assert '"/api/clip-frame"' in app
    assert "Pick a job" not in app
    assert 'STARTER_CHAIN = ["colour.balance", "colour.exposure", ' \
           '"fx.bloom",' in app
    assert '"fx.vignette", "fx.grain"]' in app
    # Starter works with no job: no job gate inside starterChain.
    starter = app[app.index("function starterChain"):]
    starter = starter[:starter.index("\n}\n")]
    assert "S.job" not in starter
    # Generating auto-selects the finished job.
    assert "loadJob(dir)" in app
    # Relight never fakes on a raw clip.
    assert "never" in app and "fakes a relight" in app
    # Stage still-only honesty + audio silent label.
    assert "Save composite (still)" in app
    assert "renders silent" in app


def test_shell_vendored_libs_offline():
    index = read("desktop", "renderer", "index.html")
    assert "http://" not in index.replace(
        "http://127.0.0.1:*", "")
    assert "https://" not in index
    for lib in ("animejs-4.2.2", "sortablejs-1.15.7",
                "floating-ui-1.7.4",
                "vanilla-colorful-0.7.2", "lucide-0.545.0"):
        assert f"vendor/{lib}/" in index
        assert os.path.isfile(os.path.join(
            RENDERER, "vendor", lib, "LICENSE"))
    # Split.js: vendored + licence kept, but NOT loaded since
    # v0.321.0 (Step 3 verify: its percentage widths were
    # overridden by flex-basis, so rail drag did nothing).
    assert "splitjs-1.6.5/split.min.js" not in index
    assert os.path.isfile(os.path.join(
        RENDERER, "vendor", "splitjs-1.6.5", "LICENSE"))
    # three.js is lazy-only: not a script tag, dynamic import in app.
    assert "three-0.180.0" not in index
    app = read("desktop", "renderer", "app.js")
    assert 'import(\n        "./vendor/three-0.180.0/three.module.min.js")' \
        in app or "vendor/three-0.180.0/three.module.min.js" in app
    assert os.path.isfile(os.path.join(
        RENDERER, "vendor", "three-0.180.0", "LICENSE"))
    readme = read("desktop", "renderer", "vendor", "README.md")
    for name in ("anime.js", "three.js", "Lucide", "SortableJS",
                 "Floating UI", "Split.js", "vanilla-colorful"):
        assert name in readme


def test_installer_still_present():
    installer = read("desktop", "renderer", "installer.html")
    assert "AMVFX" in installer
    main = read("desktop", "main.js")
    assert "installer.html" in main


def test_step3_geometry_centre_floor_and_gutters():
    """Step 3 verify (v0.321.0): centre preview >=55% at 1280.

    Reproduced defect: default rails 280+320 left centre 680px
    (53.1%) at 1280, and Split.js percentage widths were
    overridden by flex-basis so rail drag did nothing while a
    fresh Split instance leaked listeners every render.
    """
    app = read("desktop", "renderer", "app.js")
    assert "window.Split" not in app
    assert "sizes: [22, 56, 22]" not in app
    # applyLayout caps effective rails at 45% of window width.
    assert "Math.floor(w * 0.45)" in app
    assert "function applyLayout()" in app
    # Native gutters: pointer + keyboard, clamped, persisted.
    assert "rail-gutter" in app
    assert "ArrowRight" in app and "studio_layout" in app
    # Resize past 1100 auto-collapses/restores the inspector.
    assert "inspectorAutoCollapsed" in app
    assert 'addEventListener("resize"' in app
    css = read("desktop", "renderer", "styles.css")
    assert ".rail-gutter-left" in css and ".rail-gutter-right" in css
    assert "writing-mode" not in css
    # Geometry table from the applyLayout formula (defaults
    # 280/320, inspector collapsed below 1100):
    def centre(w, left=280, right=320, collapsed=False):
        if collapsed:
            return w - left
        max_rails = int(w * 0.45)
        if left + right > max_rails:
            right = max(300, min(right, max_rails - left))
        if left + right > max_rails:
            left = max(260, min(left, max_rails - right))
        assert 260 <= left <= 300 and 300 <= right <= 340
        return w - left - right
    assert centre(1920) / 1920 >= 0.55
    assert centre(1440) / 1440 >= 0.55
    assert centre(1280) == 704 and centre(1280) / 1280 >= 0.55
    assert centre(900, collapsed=True) / 900 >= 0.50
