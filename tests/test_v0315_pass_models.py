"""v0.315.1 pass model choice: inspector options truth, validation,
generate/manifest provenance governance."""
import os

import pytest

from amvfx import models_library as ml
from amvfx import settings


def fake_cache(tmp_path, repos):
    """HF-cache-shaped folders with a weight file per repo."""
    cache = tmp_path / "hub"
    for repo in repos:
        snap = cache / ("models--" + repo.replace("/", "--")) \
            / "snapshots" / "rev1"
        snap.mkdir(parents=True)
        (snap / "model.onnx").write_bytes(b"x" * 2048)
    return str(cache)


def test_options_selectable_only_downloaded_wired(tmp_path):
    cache = fake_cache(tmp_path, ["onnx-community/BiRefNet_512x512-ONNX"])
    opts = ml.pass_model_options("lite", {}, cache_dir=cache)
    alpha = {o["id"]: o for o in opts["alpha"]["options"]}
    assert alpha["alpha"]["selectable"] is True
    assert alpha["alpha"]["license"] == "MIT"
    assert alpha["alpha"]["size_bytes"] == 2048
    assert alpha["alpha-quality"]["selectable"] is False
    assert "not downloaded" in alpha["alpha-quality"]["reason"]
    assert alpha["alpha-quality"]["downloadable"] is True
    # Unwired candidate: named, never selectable even if present.
    assert alpha["alpha-ben2"]["selectable"] is False
    assert "not wired" in alpha["alpha-ben2"]["reason"]
    # Derived/source passes are honest about having no model.
    assert opts["source"]["options"][0]["id"] == "none"
    normal = {o["id"]: o for o in opts["normal"]["options"]}
    assert normal["depth-derived"]["selectable"] is True
    assert normal["normalcrafter"]["selectable"] is False
    assert normal["normalcrafter"]["reason"]  # clone/CUDA named
    assert opts["ao"]["note"].startswith("derived")


def test_validate_choices_governs():
    r = ml.validate_model_choices(
        {"alpha": "alpha-quality", "normal": "normals"}, "lite")
    assert r["alpha_quality"] is True
    assert r["profile"] == "gpu"
    assert r["model_ids"] == ["alpha-quality", "normals"]
    assert r["provenance"]["alpha"]["repo"] == \
        "onnx-community/BiRefNet-ONNX"
    assert r["provenance"]["normal"]["license"].startswith(
        "CreativeML")
    r2 = ml.validate_model_choices({"alpha": "alpha"}, "gpu")
    assert r2["alpha_quality"] is False
    r3 = ml.validate_model_choices(
        {"normal": "normalcrafter"}, "gpu")
    assert r3["normal_backend"] == "normalcrafter"


def test_validate_choices_refuses_named():
    with pytest.raises(ValueError, match="not wired"):
        ml.validate_model_choices({"depth": "depth-base"})
    with pytest.raises(ValueError, match="cannot produce"):
        ml.validate_model_choices({"depth": "alpha"})
    with pytest.raises(ValueError, match="unknown pass"):
        ml.validate_model_choices({"bogus": "alpha"})
    with pytest.raises(ValueError, match="must be an object"):
        ml.validate_model_choices(["alpha"])


def test_settings_model_choices_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    settings.update_settings(
        {"model_choices": {"alpha": "alpha-quality",
                           "bogus": "x", "depth": 3}})
    loaded = settings.load_settings()
    assert loaded["model_choices"] == {"alpha": "alpha-quality"}


def test_fingerprint_includes_choices(tmp_path):
    from amvfx.pipeline import request_fingerprint
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"1234")
    kw = dict(profile="lite", passes=["alpha", "depth"],
              alpha_quality=False, marigold_steps=4,
              normal_format="opengl", normal_backend="auto",
              alpha_backend="birefnet", key_color="green",
              key_similarity=0.25, key_smoothness=0.15,
              max_frames=0, max_width=0, start_frame=0,
              end_frame=0, output_mode="sequence",
              exr_companion=False, image_format="png",
              video_container="mp4", video_codec="h264",
              video_crf=18, export_fps=0, device="auto")
    a = request_fingerprint(str(clip), **kw)
    b = request_fingerprint(
        str(clip), model_choices={"alpha": "alpha-quality"}, **kw)
    assert a["model_choices"] is None
    assert b["model_choices"] == {"alpha": "alpha-quality"}
    # Choice for an unchosen pass canonicalises away.
    c = request_fingerprint(
        str(clip), model_choices={"normal": "normals"}, **kw)
    assert c["model_choices"] is None


def test_renderer_inspector_model_choice():
    root = os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))
    app = open(os.path.join(
        root, "desktop", "renderer", "app.js")).read()
    for needle in ("passModelHtml", "select-pass-model",
                   "download-model", "model_choices",
                   "Only downloaded, wired models are",
                   "manifest provenance"):
        assert needle in app, needle
