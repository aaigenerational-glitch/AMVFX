"""Models library honesty: partial installs, junk payloads, bad ids."""
import json
import os

import pytest

from amvfx import changelog, desktop_api
from amvfx import models_library as ml


def _snapshot(tmp_path, monkeypatch, repo="x/y"):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    snap = tmp_path / ("models--" + repo.replace("/", "--")) \
        / "snapshots" / "abc"
    snap.mkdir(parents=True)
    return snap


def test_partial_or_broken_download_is_not_installed(tmp_path, monkeypatch):
    snap = _snapshot(tmp_path, monkeypatch)
    (snap / "model.onnx.incomplete").write_bytes(b"partial")
    assert ml.is_installed("x/y") is False
    (snap / "model.onnx.incomplete").unlink()
    (snap / "empty.bin").write_bytes(b"")
    assert ml.is_installed("x/y") is False
    os.symlink("/nonexistent/blob", snap / "model.onnx")
    assert ml.is_installed("x/y") is False  # broken snapshot link
    (snap / "real.bin").write_bytes(b"weights")
    # A broken weight link beside a good file is still partial:
    # the pipeline may load exactly that broken file.
    assert ml.is_installed("x/y") is False
    (snap / "model.onnx").unlink()
    (snap / "empty.bin").unlink()
    assert ml.is_installed("x/y") is True


def test_bad_repo_ids_rejected_before_path_or_url():
    for bad in ["", "../etc", "a/b/c", "a b/c", "https://x/y", "a/.."]:
        with pytest.raises(ValueError):
            ml.validate_repo_id(bad)
        assert ml.is_installed(bad) is False
    assert ml.validate_repo_id(" owner/model-1.0 ") == "owner/model-1.0"


def test_unknown_profile_fails_loudly():
    with pytest.raises(ValueError, match="unknown profile"):
        ml.missing_for_profile("bogus")


def _fake_hf(monkeypatch, payload):
    class Resp:
        def read(self):
            return json.dumps(payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(ml.urllib.request, "urlopen",
                        lambda req, timeout=20: Resp())


def test_discover_survives_junk_payload(monkeypatch):
    _fake_hf(monkeypatch, [
        {"id": "a/b", "downloads": "many", "likes": -3,
         "tags": [123, "license:mit"], "pipeline_tag": 7},
        "junk",
        {"id": "../evil", "downloads": 999},
        {"id": "c/d", "downloads": 50, "tags": "license:apache-2.0"},
    ])
    results = ml.discover("depth", limit=10000)  # clamped, not sent raw
    assert [r["repo"] for r in results] == ["c/d", "a/b"]
    assert results[1]["downloads"] is None
    assert results[1]["likes"] is None
    assert results[1]["license"] == "mit"
    assert results[1]["pipeline_tag"] is None
    assert results[0]["license"] is None  # tags must be a list
    with pytest.raises(ValueError):
        ml.discover("depth", limit="lots")


def test_verify_repo_survives_junk_payload(monkeypatch):
    _fake_hf(monkeypatch, {"siblings": [{"rfilename": "a.bin"}, "junk",
                                        {"rfilename": 3}],
                           "downloads": "many", "cardData": "junk"})
    info = ml.verify_repo("a/b")
    assert info["files"] == ["a.bin"]
    assert info["downloads"] is None and info["license"] is None
    _fake_hf(monkeypatch, ["not", "a", "dict"])
    with pytest.raises(RuntimeError, match="unexpected"):
        ml.verify_repo("a/b")


def test_changelog_hyphen_heading_and_wrapped_items():
    entries = changelog.parse_changelog(
        "## v1.2.3 - 2026-01-01\n- first item\n  wrapped here\n"
        "## v1.2.2\n- older\n")
    assert [e["version"] for e in entries] == ["v1.2.3", "v1.2.2"]
    assert entries[0]["items"] == ["first item wrapped here"]
    assert entries[1]["date"] == ""


def test_job_frames_fps_sanity(tmp_path):
    (tmp_path / "source").mkdir()
    for raw, expected in [('{"fps": NaN}', 24.0), ('{"fps": -30}', 24.0),
                          ('{"fps": 9999}', 240.0), ('{"fps": 12}', 12.0)]:
        (tmp_path / "manifest.json").write_text(raw)
        assert desktop_api.job_frames(str(tmp_path))["fps"] == expected


def test_discover_bad_limit_is_400_not_500():
    code, payload = desktop_api.handle(
        "GET", "/api/models/discover?q=depth&limit=lots")
    assert code == 400 and "bad limit" in payload["error"]


def test_catalog_licence_truth_and_commercial_classes():
    ids = [e["id"] for e in ml.CATALOG]
    repos = [e["repo"] for e in ml.CATALOG]
    assert len(ids) == len(set(ids)) and len(repos) == len(set(repos))
    for entry in ml.CATALOG:
        ml.validate_repo_id(entry["repo"])
        assert entry["license"] and entry["notes"] and entry["media"]
        # A model the pipeline actually runs must never carry
        # non-commercial weights (MoGe-2 was listed MIT/wired while
        # its weights are CC-BY-NC-SA-4.0 and nothing calls it).
        if entry["wired"]:
            assert ml.commercial_use(entry) != "non-commercial", entry["id"]
    moge = ml.catalog_entry("moge2")
    assert moge["wired"] is False
    assert "CC-BY-NC-SA" in moge["license"]
    assert ml.commercial_use(moge) == "non-commercial"
    # Catalog repo must be the checkpoint the backend stub loads,
    # or Install downloads a model nothing ever opens.
    from amvfx.backends import MoGeBackend
    import inspect
    default = inspect.signature(MoGeBackend.__init__).parameters[
        "model_id"].default
    assert moge["repo"] == default
    assert ml.commercial_use(ml.catalog_entry("depth")) == "yes"
    assert ml.commercial_use(ml.catalog_entry("iid")) == "restricted"
    assert ml.commercial_use(ml.catalog_entry("depth-da3-metric")) == "yes"
    assert ml.commercial_use(ml.catalog_entry("moge3")) == "non-commercial"
    assert ml.commercial_use(
        ml.catalog_entry("moge3-vitg")) == "non-commercial"
    assert ml.catalog_entry("moge3-vitg")["wired"] is False
    # MapAnything: only the -apache checkpoint is Apache-2.0; the
    # default facebook/map-anything repo upstream loads first is
    # CC-BY-NC-4.0, so the catalog must never point at it.
    mapa = ml.catalog_entry("depth-mapanything")
    assert mapa["repo"] == "facebook/map-anything-apache"
    assert mapa["wired"] is False
    assert ml.commercial_use(mapa) == "yes"
    assert "facebook/map-anything" not in [
        e["repo"] for e in ml.CATALOG]
    # Alpha discovery 2026-12-15: SAM 2.1 checkpoints are
    # Apache-2.0 (temporally consistent mask, but hard mask +
    # prompt, so unwired); ViTMatte weights read Apache-2.0 on
    # HF yet its Composition-1k/Adobe DIM training data carries
    # non-commercial terms, so it must never classify "yes";
    # MODNet is Apache-2.0 but portrait-only.
    sam2 = ml.catalog_entry("alpha-sam2")
    assert sam2["repo"] == "facebook/sam2.1-hiera-large"
    assert sam2["wired"] is False
    assert ml.commercial_use(sam2) == "yes"
    vitmatte = ml.catalog_entry("alpha-vitmatte")
    assert vitmatte["wired"] is False
    assert ml.commercial_use(vitmatte) == "non-commercial"
    modnet = ml.catalog_entry("alpha-modnet")
    assert modnet["wired"] is False
    assert modnet["profile"] == "lite"
    assert ml.commercial_use(modnet) == "yes"
    # Material discovery 2026-12-16: Material Anything's estimator
    # is Apache-2.0-tagged (HF card + official repo) but built on
    # SD2.1, so RAIL keeps it restricted; it needs normal +
    # confidence-mask + prompt inputs, so it stays unwired until
    # benchmarked against the wired Marigold IID on a user clip.
    matany = ml.catalog_entry("iid-material-anything")
    assert matany["repo"] == "xanderhuang/material_estimator"
    assert matany["wired"] is False
    assert ml.commercial_use(matany) == "restricted"
    # Normal/depth discovery 2026-12-17: TIPSv2 L/14 DPT is
    # Apache-2.0 depth+normals in one pass, but its heads were
    # trained on NYU Depth V2 (indoor) only and the repo holds
    # the heads without the backbone, so it stays unwired until
    # benchmarked on a user clip against the incumbents.
    tips = ml.catalog_entry("depth-normal-tipsv2")
    assert tips["repo"] == "google/tipsv2-l14-dpt"
    assert tips["wired"] is False
    assert ml.commercial_use(tips) == "yes"
    assert "NYU" in tips["notes"] and "backbone" in tips["notes"]
    # AO/PBR discovery 2026-12-18: Marigold V2 depth/normals/
    # albedo LoRAs and Comfy Tatami texture PBR LoRAs (the first
    # catalogued AO predictor) are both Apache-2.0, but both are
    # LoRA-only repos needing the Qwen-Image-Edit-2509 base, and
    # Tatami is texture-trained with no metallic map - unwired
    # until benchmarked, never presented as install-and-run.
    mv2 = ml.catalog_entry("depth-normal-basecolor-marigold2")
    assert mv2["repo"] == "huawei-bayerlab/marigold-v2-0"
    assert mv2["wired"] is False
    assert ml.commercial_use(mv2) == "yes"
    assert "Qwen" in mv2["notes"] and "17 GB" in mv2["notes"]
    tatami = ml.catalog_entry("pbr-comfy-tatami")
    assert tatami["repo"] == "Comfy-Org/Comfy-Tatami"
    assert tatami["wired"] is False
    assert ml.commercial_use(tatami) == "yes"
    assert "ao" in tatami["pass"]
    assert "texture" in tatami["notes"]
    assert "no metallic" in tatami["notes"]
    # Alpha discovery 2026-12-19: BEN3's open checkpoint is the
    # multi-hypothesis generator only (the fusion stage behind
    # the headline numbers is proprietary) and its bundled
    # DINOv3 encoder keeps it restricted, never plain MIT;
    # PixelMatte is Apache-2.0 trimap matting (the ViTMatte
    # refinement slot without the non-commercial data caveat)
    # but two large subfolder checkpoints + a trimap input keep
    # it unwired until benchmarked on a user clip.
    ben3 = ml.catalog_entry("alpha-ben3")
    assert ben3["repo"] == "PramaLLC/BEN3"
    assert ben3["wired"] is False
    assert ml.commercial_use(ben3) == "restricted"
    assert "generator" in ben3["notes"]
    pixel = ml.catalog_entry("alpha-pixelmatte")
    assert pixel["repo"] == "WhiteYC/PixelMatte"
    assert pixel["wired"] is False
    assert ml.commercial_use(pixel) == "yes"
    assert "trimap" in pixel["notes"]
    # Discovery 2026-12-20: Distill-Any-Depth Small ONNX is the
    # Apache-2.0 lite-depth rival to the wired DA2 Small, but the
    # export is community-made, so the official-weights caveat
    # must stay in the notes; LoFT is Apache-tagged video depth
    # whose bundled DINOv3 encoder keeps it restricted; SAM 3.1
    # left SAM 2.1's Apache-2.0 for Meta's gated SAM License
    # (restricted, never "yes"/"unknown"); ViGeo 1.1 beats
    # NormalCrafter on paper but is CC-BY-NC, so it can never
    # classify commercial-safe. None is wired without a user-clip
    # benchmark.
    distill = ml.catalog_entry("depth-distill-any-depth")
    assert distill["repo"] == \
        "Neogenics1987/distill-any-depth-small-onnx"
    assert distill["wired"] is False
    assert distill["profile"] == "lite"
    assert ml.commercial_use(distill) == "yes"
    assert "xingyang1/Distill-Any-Depth" in distill["notes"]
    loft = ml.catalog_entry("depth-loft")
    assert loft["repo"] == "HorizonRobotics/LoFT"
    assert loft["wired"] is False
    assert ml.commercial_use(loft) == "restricted"
    assert "DINOv3" in loft["notes"]
    sam31 = ml.catalog_entry("alpha-sam31")
    assert sam31["repo"] == "facebook/sam3.1"
    assert sam31["wired"] is False
    assert ml.commercial_use(sam31) == "restricted"
    assert "gated" in sam31["notes"]
    vigeo = ml.catalog_entry("depth-normal-vigeo11")
    assert vigeo["repo"] == "pkqbajng/ViGeo1.1"
    assert vigeo["wired"] is False
    assert ml.commercial_use(vigeo) == "non-commercial"
    assert "NormalCrafter" in vigeo["notes"]
    # The SAM License name alone (discovery cards) must classify
    # restricted, not unknown.
    assert ml.commercial_use(
        {"license": "SAM License"}) == "restricted"
    assert ml.commercial_use(
        {"license": "LicenseRef-SAM-License"}) == "restricted"
    # Discovery 2026-12-21: the TIPSv2 ONNX export removes
    # the google entry's trust_remote_code + backbone-fetch
    # caveats but keeps its NYU-only training caveat and is
    # a community export, so the official-checkpoint check
    # must stay in the notes; BiRefNet-matting 1024 is the
    # soft-alpha sibling of the wired BiRefNet, with
    # measured soft-edge gains on animals/mixed opacity but
    # worse portraits, so it must never read as a straight
    # replacement. Neither is wired without a user-clip
    # benchmark.
    tips_onnx = ml.catalog_entry("depth-normal-tipsv2-onnx")
    assert tips_onnx["repo"] == \
        "christianengel/tipsv2-l14-dpt-ONNX"
    assert tips_onnx["wired"] is False
    assert ml.commercial_use(tips_onnx) == "yes"
    assert "trust_remote_code" in tips_onnx["notes"]
    assert "NYU" in tips_onnx["notes"]
    matting = ml.catalog_entry("alpha-birefnet-matting")
    assert matting["repo"] == "ZhengPeng7/BiRefNet-matting"
    assert matting["wired"] is False
    assert ml.commercial_use(matting) == "yes"
    assert "soft" in matting["notes"]
    assert "portraits" in matting["notes"]


def test_commercial_use_never_reads_silence_or_research_only_as_yes():
    # Discovery repos often carry no licence tag (MatAnyone) or a
    # research-only one (CHORD, Depth Pro); every spelling of
    # non-commercial must classify as such, never "yes".
    for licence in (None, "", "other", "unknown"):
        assert ml.commercial_use({"license": licence}) == "unknown"
    for licence in ("CC BY-NC 4.0", "cc-by-nc-sa-4.0",
                    "Ubisoft Machine Learning License (Research-Only)",
                    "NTU S-Lab License 1.0 (non-commercial)",
                    "Apple Machine Learning Research Model",
                    "FLUX.1 [dev] Non-Commercial License",
                    "noncommercial research",
                    # RGB<->X weights: the Adobe Research License
                    # grants noncommercial research only without
                    # spelling it in the licence name.
                    "Adobe Research License",
                    "for research purposes only",
                    # Normal discovery 2026-12-17 spellings:
                    # PINE weights (Apache-2.0 code does not
                    # cover them), TransNormal-2 (CC BY-NC plus
                    # the FLUX non-commercial terms), HyDen
                    # MoGe-v2 normals (FAIR licence).
                    "CC BY-NC 4.0",
                    "Apache License 2.0; CC BY-NC 4.0",
                    "FLUX Non-Commercial License v2.1",
                    "FAIR Noncommercial Research License",
                    # NVIDIA Source Code License: research or
                    # evaluation only, unspelled in its name -
                    # and never confused with the commercially
                    # usable NVIDIA Open Model License.
                    "NVIDIA Source Code License",
                    "nvidia-source-code-license-nc",
                    # Qwen Research License Agreement
                    # (Qwen-Image-2.1 class): non-commercial
                    # research/evaluation only - never confused
                    # with the Apache-2.0 Qwen-Image-Edit base.
                    "Qwen Research License Agreement",
                    "qwen-research-license"):
        assert ml.commercial_use({"license": licence}) == \
            "non-commercial", licence
    assert ml.commercial_use({"license": "apache-2.0"}) == "yes"
    assert ml.commercial_use(
        {"license": "CreativeML Open RAIL++-M"}) == "restricted"
    # HF licence-tag spellings + house licences with conditions:
    # usable commercially, never plain "yes", never "unknown"
    # (which would hide that the terms have actually been read).
    for licence in ("openrail++", "cc-by-sa-4.0", "CC BY-SA 4.0",
                    "nvidia-open-model-license",
                    "NVIDIA Open Model License",
                    "Stability AI Community License",
                    # Alpha discovery 2026-12-19 spellings: the
                    # DINOv3 License allows commercial use with
                    # use bans + same-terms redistribution, so a
                    # checkpoint bundling the encoder under an
                    # MIT tag (BEN3, BiRefNet-V2) is restricted,
                    # never plain "yes"; the LTX-2.x Community
                    # License is free only under its revenue cap.
                    "DINOv3 License", "dinov3-license",
                    "MIT; DINOv3 License (bundled encoder)",
                    "LTX-2.x Community License Agreement",
                    "ltx-2.x-community-license"):
        assert ml.commercial_use({"license": licence}) == \
            "restricted", licence
    stable = ml.catalog_entry("normal-stablenormal")
    assert stable["wired"] is False
    assert ml.commercial_use(stable) == "restricted"


def test_discover_reports_commercial_class(monkeypatch):
    _fake_hf(monkeypatch, [
        {"id": "a/nc", "downloads": 3, "tags": ["license:cc-by-nc-4.0"]},
        {"id": "a/silent", "downloads": 2, "tags": []},
        {"id": "a/free", "downloads": 1, "tags": ["license:mit"]},
        # House licences tag license:other; the real name rides
        # in cardData.license_name and must not read "unknown".
        {"id": "a/house", "downloads": 4, "tags": ["license:other"],
         "cardData": {"license": "other",
                      "license_name": "dinov3-license"}},
    ])
    by_repo = {r["repo"]: r for r in ml.discover("alpha")}
    assert by_repo["a/nc"]["commercial"] == "non-commercial"
    assert by_repo["a/silent"]["commercial"] == "unknown"
    assert by_repo["a/free"]["commercial"] == "yes"
    assert by_repo["a/house"]["license"] == "dinov3-license"
    assert by_repo["a/house"]["commercial"] == "restricted"


def test_verify_repo_reads_house_licence_name(monkeypatch):
    _fake_hf(monkeypatch, {
        "siblings": [{"rfilename": "model.safetensors"}],
        "cardData": {"license": "other",
                     "license_name": "ltx-2.x-community-license"}})
    info = ml.verify_repo("a/b")
    assert info["license"] == "ltx-2.x-community-license"
    assert ml.commercial_use(info) == "restricted"


def test_morning_discovery_metallic_gap_models_are_licence_warnings():
    # 2026-12-22 morning discovery: the three models that fill
    # the metallic head Marigold V2 / Comfy Tatami lack are all
    # non-commercial on their official cards/LICENSE, so they
    # are catalogued unwired as licence warnings, never wired.
    expected = {
        "pbr-spellcast3d-metallic-rough":
            "IgorAherne/spellcast3d-marigold-metallic-rough-qwen-image-2.1",
        "pbr-ubisoft-chord": "Ubisoft/ubisoft-laforge-chord",
        "iid-rgb-to-x": "zheng95z/rgb-to-x",
    }
    for model_id, repo in expected.items():
        entry = ml.catalog_entry(model_id)
        assert entry is not None, model_id
        assert entry["repo"] == repo
        assert entry["wired"] is False
        assert entry["media"] == "image"
        assert "metallic" in entry["pass"]
        assert ml.commercial_use(entry) == "non-commercial", model_id
        assert "2026-12-22" in entry["notes"]
    spell = ml.catalog_entry("pbr-spellcast3d-metallic-rough")
    assert "cannot be" in spell["notes"]
    assert "commercial tool" in spell["notes"]
    chord = ml.catalog_entry("pbr-ubisoft-chord")
    assert "gated" in chord["notes"]
    rgbx = ml.catalog_entry("iid-rgb-to-x")
    assert "interior" in rgbx["notes"]
    # The house licence names alone (as HF license_name tags
    # would carry them) must also read non-commercial, not
    # "unknown" or "yes".
    for licence in ("qwen-research-license",
                    "ubisoft-machine-learning-license-research-only",
                    "adobe-research-license"):
        assert ml.commercial_use({"license": licence}) == \
            "non-commercial", licence


def test_morning_discovery_prism_flux_and_ltx_alpha_unwired():
    # 2026-12-23 morning discovery: PRISM-Flux is the first
    # catalogued Apache-2.0 roughness+metallic candidate (the
    # Dec 22 trio was all non-commercial) but publishes no
    # benchmark, and LTX Alpha Gen is a gated, revenue-capped
    # video matte - both unwired until a user-clip benchmark.
    prism = ml.catalog_entry("iid-prism-flux")
    assert prism is not None
    assert prism["repo"] == "adirik/prism-flux2-klein-4B"
    assert prism["wired"] is False
    assert prism["media"] == "image"
    for head in ("basecolor", "normal", "depth", "roughness",
                 "metallic"):
        assert head in prism["pass"], head
    assert ml.commercial_use(prism) == "yes"
    assert "benchmark" in prism["notes"]
    assert "2026-12-23" in prism["notes"]
    ltx = ml.catalog_entry("alpha-ltx-alpha-gen")
    assert ltx is not None
    assert ltx["repo"] == "Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen"
    assert ltx["wired"] is False
    assert ltx["media"] == "video"
    assert ml.commercial_use(ltx) == "restricted"
    assert "gated" in ltx["notes"]
    assert "revenue cap" in ltx["notes"]
    assert "2026-12-23" in ltx["notes"]
    # The LTX house licence name alone (as an HF license_name
    # tag would carry it) must read restricted, not unknown.
    assert ml.commercial_use(
        {"license": "ltx-2.x-community-license"}) == "restricted"
    # Catalog grew by exactly these two; wired set unchanged.
    assert len(ml.CATALOG) == 45
    assert sum(1 for e in ml.CATALOG if e["wired"]) == 6

def test_morning_discovery_20261224_mike0021_omnisam_pp_matting():
    # 2026-12-24: Mike0021 licence finally verifiable on the
    # official card (Apache-2.0, author benchmark vs Marigold
    # IID); OmniSAM head is Apache only over a restricted
    # SAM/DINOv3 stack; PP-MattingV2 ONNX is a human-only lite
    # soft-alpha candidate. All unwired, wired set unchanged.
    mike = ml.catalog_entry("iid-mike0021-pbr-lora")
    assert mike["repo"] == "Mike0021/qwen-image-edit-2511-pbr-lora"
    assert mike["wired"] is False and mike["media"] == "image"
    assert ml.commercial_use(mike) == "yes"
    assert "0.255" in mike["notes"] and "0.444" in mike["notes"]
    assert "2026-12-24" in mike["notes"]
    omni = ml.catalog_entry("alpha-omnisam-fusion-head")
    assert omni["wired"] is False
    assert ml.commercial_use(omni) == "restricted"
    assert "SAM License" in omni["license"]
    pp = ml.catalog_entry("alpha-pp-mattingv2-human-onnx")
    assert pp["wired"] is False and pp["profile"] == "lite"
    assert ml.commercial_use(pp) == "yes"
    assert "Human-only" in pp["notes"]
    assert sum(1 for e in ml.CATALOG if e["wired"]) == 6
