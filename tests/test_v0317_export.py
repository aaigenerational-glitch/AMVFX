"""v0.321.0 Export piece sections: per-piece preview thumbnails
+ toggles (exclude_pieces), looks/starter-preset previews on the
current frame."""
import json
import os

import numpy as np

from amvfx import export_pieces, io_utils, timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def make_job(tmp_path, frames=4):
    job = tmp_path / "job"
    job.mkdir()
    passes = ["source", "alpha", "depth", "normal", "basecolor",
              "roughness", "metallic", "specular", "ao"]
    for name in passes:
        folder = job / name
        folder.mkdir()
        for i in range(frames):
            img = np.full((48, 64, 3), 0.4, np.float32)
            img[..., 0] = 0.3 + i * 0.05
            if name == "alpha":
                img[:] = 0.0
                img[10:40, 20:44] = 1.0
            io_utils.save_png(
                str(folder / f"frame_{i + 1:04d}.png"), img)
    (job / "manifest.json").write_text(json.dumps({
        "frames": frames, "fps": 24, "resolution": [64, 48],
        "passes": passes, "scene_cuts": [], "warnings": []}))
    return str(job)


def test_piece_previews_sections_thumbs_no_solve(tmp_path):
    job = make_job(tmp_path)
    tl = timeline.build_timeline(job)
    result = export_pieces.piece_previews(
        tl, str(tmp_path / "previews"), job_dir=job, frame=1)
    groups = [s["group"] for s in result["sections"]]
    assert groups[0] == "composite"
    assert "layers" in groups and "passes" in groups
    assert "stage" in groups
    pieces = {p["id"]: p for s in result["sections"]
              for p in s["pieces"]}
    assert "composite" in pieces and "pass-alpha" in pieces
    assert "stage-character" in pieces
    for piece in pieces.values():
        if piece["thumb"]:
            assert os.path.isfile(piece["thumb"])
            thumb = io_utils.load_image(piece["thumb"])
            # Aspect kept (64x48 source, never squeezed).
            assert abs(thumb.shape[1] / thumb.shape[0]
                       - 64 / 48) < 0.05
    # Clean plate preview never triggers the solve.
    assert not os.path.isdir(
        os.path.join(job, "clean_plate_export"))
    skipped = {s["piece"]: s["reason"]
               for s in result["skipped"]}
    assert "preview never triggers" in skipped["clean-plate"]
    # Cache: second call reuses thumbs.
    again = export_pieces.piece_previews(
        tl, str(tmp_path / "previews"), job_dir=job, frame=1)
    assert again["piece_count"] == result["piece_count"]


def test_exclude_pieces_toggle(tmp_path):
    job = make_job(tmp_path)
    tl = timeline.build_timeline(job)
    out = str(tmp_path / "pieces")
    report = export_pieces.export_pieces(
        tl, out, groups=["composite", "passes"],
        exclude_pieces=["pass-depth", "pass-normal"])
    ids = [p["id"] for p in report["pieces"]]
    assert "composite" in ids and "pass-alpha" in ids
    assert "pass-depth" not in ids and "pass-normal" not in ids
    skipped = {s["piece"]: s["reason"]
               for s in report["skipped"]}
    assert skipped["pass-depth"] == "toggled off in Export pieces"
    assert not os.path.exists(os.path.join(out, "pass-depth"))


def test_preset_previews_route(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    from amvfx.desktop_api import handle
    img = tmp_path / "frame.png"
    io_utils.save_png(str(img),
                      np.full((54, 96, 3), 0.5, np.float32))
    code, body = handle(
        "POST", "/api/effects/preset-previews",
        {"image": str(img), "frame": 0})
    assert code == 200 and body["preview_count"] >= 3
    for row in body["previews"]:
        assert os.path.isfile(row["path"])
    code, body = handle(
        "POST", "/api/timeline/piece-previews",
        {"timeline": "nope"})
    assert code == 400


def test_export_renderer_wiring():
    app = read("desktop", "renderer", "app.js")
    for marker in ("pieceSectionsHtml", "data-piece-toggle",
                   "exclude_pieces", "ensurePiecePreviews",
                   "ensureLookPreviews", "presetThumbsColor",
                   "/api/effects/preset-previews",
                   "piece-previews-refresh", "piece-alpha"):
        assert marker in app, marker
    css = read("desktop", "renderer", "styles.css")
    assert ".piece-grid" in css and "object-fit:contain" in css
    assert read("VERSION").strip() == "0.321.0"
