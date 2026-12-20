"""Batch D truth fixes (relight / character_stage / looks /
models_library). Each test pins a verified defect:

1. Relight settings: quoted/bool numbers and junk colour/style/
   enabled/kind fall back WITH adjustment notes (were silent/coerced).
2. Unknown/duplicate/malformed lights and unknown setting keys are
   reported, duplicates dropped (first wins).
3. Animation junk (easing/loop/mid_at/unknown fields) is reported.
4. Colour channels refuse bool/quoted; rgb_to_hex huge int clips;
   preset_label names the choices.
5. relight_frame dtype truth: uint8/uint16 scale, bool/complex
   refused, NaN pass named, RGBA alpha uses channel 3, unknown
   pass reported in derived.
6. Directly-constructed junk settings re-clean instead of crashing;
   dict settings accepted.
7. apply_overrides refuses a bare string / non-string items and
   reports bad values.
8. relight_job record carries adjustments + warnings and reports a
   header-vs-decoded frame-count mismatch.
9. preset_previews validates max_width, warns on a corrupt pass,
   and isolates one preset's failure from the rest.
10. Stage dtype truth (uint16 scales, bool/complex refused).
11. Stage survives 1-row/1-column frames; contact_shadow accepts
    HxWx1 alpha and validates depth before its early return.
12. Stage rounding/clip adjustments; place_character reports
    depth-ignored-with-scale and refuses absurd plates.
13. Every built-in look survives 1-row/1-column frames (outline
    gradient crashed).
14. Look.from_dict reports unknown fields; adjustments are
    per-instance, not a shared class list.
15. .cube title fallback for None/bytes; read_cube refuses
    data-before-size, duplicate headers, excess rows.
16. commercial_use is a whitelist: proprietary/house licences are
    unknown, dual OR licences can pick the permissive side.
17. Model completeness: marker for another repo is not evidence,
    zero-byte config.json is missing/broken, relpaths normalise.
18. Remove/prune refuse links to another model / non-model folders.
19. ensure_profile_ready/models_needed refuse unknown profile/pass.
20. Discovery dedupes + merges licences, strict limit, network
    error wrapped; verify_repo refuses private/weightless repos
    and normalises a licence list.
"""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from amvfx import character_stage as cs  # noqa: E402
from amvfx import looks, models_library as ml, relight  # noqa: E402

SRC = np.full((8, 8, 3), 0.5, np.float32)


def _job(tmp_path, frames=3):
    import cv2
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    for i in range(frames):
        cv2.imwrite(str(job / "source" / f"frame_{i:04d}.png"),
                    np.full((8, 8, 3), 100 + i * 20, np.uint8))
    return job


# 1 -----------------------------------------------------------------
def test_relight_settings_coercion_and_fallbacks_reported():
    s = relight.RelightSettings.from_dict({
        "exposure": "2.5", "ambient_intensity": True,
        "ambient_color": "junk", "style": "junk", "cel_steps": 99,
        "composite_alpha": "yes",
        "key": {"enabled": "yes", "kind": "junk", "color": "junk"}})
    assert s.exposure == 1.0 and s.cel_steps == 6
    assert s.style == "anime" and s.composite_alpha is True
    notes = "\n".join(s.adjustments)
    for fragment in ("exposure '2.5' is not a number",
                     "ambient_intensity True is not a number",
                     "ambient_color", "style", "cel_steps 99",
                     "composite_alpha", "key.enabled", "key.kind",
                     "key.color"):
        assert fragment in notes, fragment
    # Clean round-trip stays note-free.
    clean = relight.RelightSettings()
    assert relight.RelightSettings.from_dict(
        clean.to_dict()).adjustments == []


# 2 -----------------------------------------------------------------
def test_relight_unknown_and_duplicate_lights_reported():
    s = relight.RelightSettings.from_dict({
        "exposuree": 5,
        "lights": [42, {"name": "key", "intensity": 2, "bogus": 1},
                   {"name": "key", "intensity": 3}]})
    assert [l.name for l in s.lights] == ["key", "fill", "rim", "back"]
    assert s.light("key").intensity == 2  # first duplicate wins
    notes = "\n".join(s.adjustments)
    assert "unknown setting 'exposuree'" in notes
    assert "duplicate light 'key'" in notes
    assert "unknown light setting key.bogus" in notes
    assert "lights entry 42" in notes
    s2 = relight.RelightSettings.from_dict(
        {"lights": {"key": {"intensity": 9}}})
    assert s2.light("key").intensity != 9
    assert any("lights is not a list" in n for n in s2.adjustments)


# 3 -----------------------------------------------------------------
def test_animation_junk_reported():
    notes = []
    anim = relight.clean_animation({
        "easing": "junk", "loop": "junk", "mid_at": 99, "bogus": 1,
        "mid": {"key": {"azimuth": 10, "bogus": 1}},
        "end": {"exposure": "2", "nope": 1}}, notes)
    assert anim["easing"] == "linear" and anim["mid_at"] == 0.95
    assert "loop" not in anim
    joined = "\n".join(notes)
    for fragment in ("animation.easing", "animation.loop",
                     "animation.mid_at", "unknown animation key",
                     "unknown animation field",
                     "animation.end.exposure",
                     "unknown animation target"):
        assert fragment in joined, fragment


# 4 -----------------------------------------------------------------
def test_colour_validation_and_preset_label():
    for bad in [(True, 0, 0), ("1", 0, 0), (np.True_, 0, 0)]:
        with pytest.raises(ValueError, match="must be numbers"):
            relight.hex_to_rgb(bad)
    with pytest.raises(ValueError, match="bad hex colour"):
        relight.hex_to_rgb(123456)
    assert relight.rgb_to_hex((10 ** 400, 0, 0)) == "#ff0000"
    with pytest.raises(ValueError, match="choose from"):
        relight.preset_label("nope")


# 5 -----------------------------------------------------------------
def test_relight_frame_dtype_truth_and_alpha_channel():
    uint8 = relight.relight_frame(np.full((8, 8, 3), 128, np.uint8))
    assert uint8.mean() == pytest.approx(
        relight.relight_frame(SRC).mean(), abs=0.02)
    for bad in (np.ones((8, 8, 3), bool),
                np.full((8, 8, 3), 0.5 + 1j),
                np.full((8, 8, 3), 128, np.int32)):
        with pytest.raises(ValueError):
            relight.relight_frame(bad)
    with pytest.raises(ValueError, match="depth pass contains"):
        relight.relight_frame(
            SRC, {"depth": np.full((8, 8), np.nan, np.float32)})
    rgba_alpha = np.dstack([np.ones((8, 8))] * 3
                           + [np.zeros((8, 8))]).astype(np.float32)
    out, comp = relight.relight_frame(
        SRC, {"alpha": rgba_alpha, "depht": np.ones((8, 8), np.float32)},
        return_components=True)
    # Alpha 0 composites the plate back exactly (mean-averaging the
    # four channels used to give alpha 0.75 and leak the relight).
    assert np.allclose(out, SRC)
    assert any("unknown pass 'depht'" in d for d in comp["derived"])


# 6 -----------------------------------------------------------------
def test_direct_junk_settings_reclean_and_dict_settings():
    junk = relight.RelightSettings(
        ambient_color="junk", style="junk",
        cel_steps=float("nan"), composite_alpha="yes")
    junk.light("key").kind = "junk"
    junk.light("key").enabled = "yes"
    out = relight.relight_frame(SRC, settings=junk)
    assert out.shape == SRC.shape and np.isfinite(out).all()
    assert relight.relight_frame(
        SRC, settings={"exposure": 2}).shape == SRC.shape
    with pytest.raises(ValueError, match="settings must be"):
        relight.relight_frame(SRC, settings="sunset")
    with pytest.raises(ValueError, match="passes must be a dict"):
        relight.relight_frame(SRC, passes=[])


# 7 -----------------------------------------------------------------
def test_apply_overrides_type_and_value_truth():
    s = relight.RelightSettings()
    with pytest.raises(ValueError, match="list of name=value"):
        relight.apply_overrides(s, "key.intensity=2")
    with pytest.raises(ValueError, match="name=value"):
        relight.apply_overrides(s, [42])
    relight.apply_overrides(s, ["key.color=junk", "exposure=abc"])
    assert s.light("key").color == "#ffd9a8" and s.exposure == 1.0
    assert any("key.color" in n for n in s.adjustments)
    assert any("exposure" in n for n in s.adjustments)


# 8 -----------------------------------------------------------------
def test_relight_job_record_adjustments_and_count_mismatch(
        tmp_path, monkeypatch):
    job = _job(tmp_path, frames=3)
    settings = relight.RelightSettings.from_dict({"exposure": 999})
    orig = relight.pass_frame_count
    monkeypatch.setattr(
        relight, "pass_frame_count",
        lambda d, name: 5 if name == "source" else orig(d, name))
    record = relight.relight_job(str(job), settings=settings)
    assert record["frames"] == 3
    assert record["adjustments"] == settings.adjustments
    assert any("settings adjusted: exposure" in w
               for w in record["warnings"])
    assert any("frame count mismatch" in w and "5" in w
               for w in record["warnings"])
    on_disk = json.loads(
        (job / "relight_settings.json").read_text())
    assert on_disk["adjustments"] == settings.adjustments


# 9 -----------------------------------------------------------------
def test_preset_previews_max_width_corrupt_pass_and_isolation(
        tmp_path, monkeypatch):
    job = _job(tmp_path, frames=1)
    (job / "depth").mkdir()
    (job / "depth" / "frame_0000.png").write_bytes(b"junk")
    for bad in (-5, "x", True, 12.5):
        with pytest.raises(ValueError, match="max_width"):
            relight.preset_previews(str(job), max_width=bad)
    previews = relight.preset_previews(str(job))
    assert [p["preset"] for p in previews] == relight.preset_names()
    assert any("depth pass frame 1 is unreadable" in w
               for w in previews[0]["warnings"])
    assert "depth" not in previews[0]["used_passes"]

    from amvfx import io_utils
    real_save = io_utils.save_png

    def flaky(path, img):
        if path.endswith("sunset.png"):
            raise OSError("disk full")
        return real_save(path, img)

    monkeypatch.setattr(io_utils, "save_png", flaky)
    with pytest.raises(RuntimeError, match="sunset"):
        relight.preset_previews(str(job))
    # The other presets still rendered and were indexed.
    index = json.loads(
        (job / "preset_previews" / "preset_previews.json")
        .read_text())
    assert len(index) == len(relight.preset_names()) - 1
    assert "sunset" not in [p["preset"] for p in index]


# 10 ----------------------------------------------------------------
def test_stage_dtype_truth():
    plate = np.full((4, 4, 3), 32768, np.uint16)
    assert cs.sample_plate(plate)["mean_color"][0] == pytest.approx(
        0.5, abs=0.01)
    for bad in (np.ones((4, 4, 3), bool),
                np.full((4, 4, 3), 0.5 + 1j),
                np.full((4, 4, 3), 128, np.int32)):
        with pytest.raises(ValueError):
            cs.sample_plate(bad)


# 11 ----------------------------------------------------------------
def test_stage_tiny_frames_and_depth_validation():
    for shape in [(1, 1, 3), (1, 5, 3), (5, 1, 3)]:
        out = cs.composite(np.full(shape, 0.5, np.float32),
                           np.ones(shape[:2], np.float32),
                           np.full(shape, 0.2, np.float32))
        assert out["image"].shape == shape
    assert cs.contact_shadow(
        np.ones((4, 4, 1), np.float32)).shape == (4, 4)
    # Depth is validated even when the shadow would early-return.
    with pytest.raises(ValueError, match="depth shape"):
        cs.contact_shadow(np.ones((4, 4), np.float32),
                          depth=np.ones((3, 3), np.float32),
                          opacity=0)
    with pytest.raises(ValueError, match="depth shape"):
        cs.contact_shadow(np.zeros((4, 4), np.float32),
                          depth=np.ones((3, 3), np.float32))


# 12 ----------------------------------------------------------------
def test_stage_adjustment_reporting_and_plate_guards():
    notes = []
    cs.contact_shadow(np.ones((8, 8), np.float32), softness=6.6,
                      adjustments=notes)
    assert any("shadow_softness 6.6" in n for n in notes)
    notes = []
    cs.rim_light(SRC, np.ones((8, 8), np.float32), [255, 0, 0],
                 width=2.6, adjustments=notes)
    assert any("rim_width 2.6" in n for n in notes)
    assert any("bright_color" in n and "0..255" in n for n in notes)
    with pytest.raises(ValueError, match="bright_color"):
        cs.rim_light(SRC, np.ones((8, 8), np.float32), ["1", 0, 0])
    placed = cs.place_character(SRC, np.ones((8, 8), np.float32),
                                (16, 16), scale=0.5, depth_value=1.0)
    assert placed["placement"]["depth_value"] is None
    assert any("depth_value ignored" in n
               for n in placed["placement"]["adjustments"])
    with pytest.raises(ValueError, match="plate_shape"):
        cs.place_character(SRC, np.ones((8, 8), np.float32),
                           (np.True_, 8))
    with pytest.raises(ValueError, match="64 megapixels"):
        cs.place_character(SRC, np.ones((8, 8), np.float32),
                           (100000, 100000))


# 13 ----------------------------------------------------------------
def test_all_builtin_looks_survive_tiny_frames():
    for shape in [(1, 1, 3), (1, 5, 3), (5, 1, 3)]:
        img = np.random.default_rng(1).random(shape).astype(np.float32)
        for look in looks.BUILTIN_LOOKS:
            out = looks.apply_look(img, look)
            assert out.shape == shape and np.isfinite(out).all(), \
                (look.name, shape)


# 14 ----------------------------------------------------------------
def test_look_unknown_fields_and_adjustment_isolation():
    look = looks.Look.from_dict({"gammaa": 2, "gamma": 99})
    assert any("unknown look field 'gammaa'" in n
               for n in look.adjustments)
    assert any("gamma 99" in n for n in look.adjustments)
    a, b = looks.Look(), looks.Look()
    a.adjustments.append("pollution")
    assert b.adjustments == []


# 15 ----------------------------------------------------------------
def test_cube_title_fallback_and_read_strictness(tmp_path):
    lut = np.zeros((2, 2, 2, 3), np.float32)
    for title in (None, b"Hi", ""):
        path = tmp_path / "x.cube"
        looks.write_cube(str(path), lut, title=title)
        assert path.read_text().splitlines()[0] == \
            'TITLE "AMVFX Look"'
    rows = "0 0 0\n" * 8
    for label, text in [
            ("rows-first", rows + "LUT_3D_SIZE 2\n"),
            ("dup-domain", "LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\n"
                           "DOMAIN_MIN 0 0 0\n" + rows),
            ("title-after", "LUT_3D_SIZE 2\n" + rows + 'TITLE "x"\n'),
            ("excess", "LUT_3D_SIZE 2\n" + rows + "0 0 0\n")]:
        path = tmp_path / "y.cube"
        path.write_text(text)
        with pytest.raises(ValueError):
            looks.read_cube(str(path))


# 16 ----------------------------------------------------------------
def test_commercial_use_whitelist():
    for licence in ("Proprietary", "All rights reserved",
                    "Some House License", "Limited Use License"):
        assert ml.commercial_use({"license": licence}) == "unknown", \
            licence
    assert ml.commercial_use(
        {"license": "MIT OR CC-BY-NC-4.0"}) == "yes"
    assert ml.commercial_use(
        {"license": ["mit", "cc-by-nc-4.0"]}) == "non-commercial"
    assert ml.commercial_use({"license": "GPL-3.0"}) == "restricted"
    assert ml.commercial_use({"license": "CC-BY-4.0"}) == "yes"
    for entry in ml.CATALOG:  # catalog classes unchanged in kind
        assert ml.commercial_use(entry) in (
            "yes", "restricted", "non-commercial")


# 17 ----------------------------------------------------------------
def test_model_marker_and_zero_byte_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = ml._repo_folder("owner/model")
    snap = os.path.join(folder, "snapshots", "abc")
    os.makedirs(snap)
    with open(os.path.join(snap, "model.safetensors"), "wb") as f:
        f.write(b"x" * 10)
    open(os.path.join(snap, "config.json"), "wb").close()
    marker = os.path.join(folder, ".amvfx-expected.json")
    with open(marker, "w") as f:
        json.dump({"repo": "other/model",
                   "files": ["model.safetensors", "config.json"]}, f)
    state = ml.model_state("owner/model")
    assert state["completeness_verified"] is False
    assert state["expected_files"] == 0
    with open(marker, "w") as f:
        json.dump({"repo": "owner/model",
                   "files": ["model.safetensors", "config.json"]}, f)
    state = ml.model_state("owner/model")
    assert state["state"] == "partial"
    assert state["missing_files"] == ["config.json"]
    assert ml._safe_relpaths(
        ["./a.txt", "a//b.txt", "C:/x.txt", "dir/"]) == \
        ["a.txt", "a/b.txt"]


# 18 ----------------------------------------------------------------
def test_remove_prune_refuse_foreign_links(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    docs = tmp_path / "docs"
    (docs / "blobs").mkdir(parents=True)
    (docs / "blobs" / "abc.etag.incomplete").write_bytes(b"123")
    (docs / "blobs" / "abc").write_bytes(b"1234")
    os.symlink(docs, ml._repo_folder("owner/linked"))
    with pytest.raises(ValueError, match="refusing to clean"):
        ml.prune_stale_incomplete("owner/linked")
    assert (docs / "blobs" / "abc.etag.incomplete").exists()

    other = ml._repo_folder("owner/other")
    os.makedirs(os.path.join(other, "snapshots"))
    with open(os.path.join(other, "snapshots", "w.safetensors"),
              "wb") as f:
        f.write(b"x")
    os.symlink(other, ml._repo_folder("owner/alias"))
    with pytest.raises(ValueError, match="refusing to remove"):
        ml.remove_model("owner/alias")
    assert os.path.isdir(other)  # the other model survives


# 19 ----------------------------------------------------------------
def test_unknown_profile_and_pass_refused():
    with pytest.raises(ValueError, match="unknown profile"):
        ml.ensure_profile_ready("bogus")
    with pytest.raises(ValueError, match="unknown pass"):
        ml.ensure_profile_ready("lite", passes=["bogus"])
    with pytest.raises(ValueError, match="unknown profile"):
        ml.models_needed("bogus", ["alpha"])
    assert ml.models_needed("lite", ["source"]) == []


# 20 ----------------------------------------------------------------
def _fake_hf(monkeypatch, payload):
    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(payload).encode()

    monkeypatch.setattr(ml.urllib.request, "urlopen",
                        lambda req, timeout=20: Resp())


def test_discover_and_verify_truth(monkeypatch):
    _fake_hf(monkeypatch, [
        {"id": "a/b", "downloads": 5,
         "tags": ["license:mit", "license:cc-by-nc-4.0"]},
        {"id": "a/b", "downloads": 9, "tags": ["license:mit"],
         "gated": "manual"}])
    results = ml.discover("depth")
    assert len(results) == 1  # deduped
    assert results[0]["commercial"] == "non-commercial"
    assert results[0]["gated"] is True
    assert results[0]["downloads"] == 9
    for bad in ("20", 20.9, True):
        with pytest.raises(ValueError, match="bad discovery limit"):
            ml.discover("depth", limit=bad)

    def down(req, timeout=20):
        raise OSError("net down")

    monkeypatch.setattr(ml.urllib.request, "urlopen", down)
    with pytest.raises(RuntimeError, match="not reachable"):
        ml.discover("depth")

    _fake_hf(monkeypatch, {"private": True, "siblings": [
        {"rfilename": "m.safetensors"}]})
    with pytest.raises(RuntimeError, match="private"):
        ml.verify_repo("a/b")
    _fake_hf(monkeypatch, {"siblings": [{"rfilename": "README.md"}]})
    with pytest.raises(RuntimeError, match="no model weight"):
        ml.verify_repo("a/b")
    _fake_hf(monkeypatch, {
        "siblings": [{"rfilename": "m.safetensors"}],
        "cardData": {"license": ["mit", "cc-by-nc-4.0"]}})
    info = ml.verify_repo("a/b")
    assert info["license"] == "mit; cc-by-nc-4.0"
    assert ml.commercial_use(info) == "non-commercial"
