"""Model library: catalog, install state, verified installs, discovery.

The Models tab shows every model AMVFX can use (wired into the
pipeline) plus discoverable candidates for each pass. Installing a
model verifies the Hugging Face repo exists first, then downloads it
into the local HF cache with progress. Generating auto-installs any
missing model for the chosen profile (and the GPU Python deps when
the GPU profile is picked on a lite install), so "GPU" never just
fails because only requirements-lite was installed.
"""
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

# pass -> candidate models. wired=True means the pipeline uses it today;
# others are discoverable/installable for evaluation and future wiring.
CATALOG = [
    {"id": "depth", "pass": "depth", "name": "Depth Anything V2 Small (ONNX)",
     "repo": "onnx-community/depth-anything-v2-small", "profile": "lite",
     "license": "Apache-2.0", "wired": True, "media": "video+image",
     "notes": "Default depth, CPU-friendly."},
    {"id": "depth-base", "pass": "depth", "name": "Depth Anything V2 Base",
     "repo": "depth-anything/Depth-Anything-V2-Base-hf", "profile": "gpu",
     "license": "CC-BY-NC-4.0 (non-commercial)", "wired": False,
     "media": "video+image", "notes": "Sharper depth; non-commercial licence."},
    {"id": "depth-video", "pass": "depth", "name": "Video Depth Anything (Small)",
     "repo": "depth-anything/Video-Depth-Anything-Small", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video",
     "notes": "Temporally consistent video depth."},
    {"id": "moge2", "pass": "depth+normal", "name": "MoGe-2 ViT-L (metric depth+normal)",
     "repo": "Ruicheng/moge-2-vitl-normal", "profile": "gpu",
     "license": "CC-BY-NC-SA-4.0 weights (non-commercial); code MIT",
     "wired": False, "media": "image",
     "notes": "Metric geometry; backend stub only (not in the Generate "
              "pipeline), optional moge package. Weights are "
              "non-commercial per microsoft/MoGe and the HF card - "
              "the code being MIT does not cover the weights. "
              "Verified 2026-12-12."},
    {"id": "alpha", "pass": "alpha", "name": "BiRefNet 512 (ONNX)",
     "repo": "onnx-community/BiRefNet_512x512-ONNX", "profile": "lite",
     "license": "MIT", "wired": True, "media": "video+image",
     "notes": "Default matte/cutout."},
    {"id": "alpha-quality", "pass": "alpha", "name": "BiRefNet 1024 (ONNX)",
     "repo": "onnx-community/BiRefNet-ONNX", "profile": "gpu",
     "license": "MIT", "wired": True, "media": "video+image",
     "notes": "High-quality matte (--alpha-quality)."},
    {"id": "normals", "pass": "normal", "name": "Marigold Normals v1.1",
     "repo": "prs-eth/marigold-normals-v1-1", "profile": "gpu",
     "license": "CreativeML Open RAIL++-M", "wired": True,
     "media": "video+image", "notes": "Model normals (GPU profile)."},
    {"id": "iid", "pass": "basecolor+roughness+metallic",
     "name": "Marigold IID Appearance v1.1",
     "repo": "prs-eth/marigold-iid-appearance-v1-1", "profile": "gpu",
     "license": "CreativeML Open RAIL++-M", "wired": True,
     "media": "video+image",
     "notes": "Base color / roughness / metallic (GPU profile)."},
    {"id": "depth-da3-small", "pass": "depth",
     "name": "Depth Anything 3 Small",
     "repo": "depth-anything/DA3-SMALL", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video+image",
     "notes": "DA3 any-view small; Apache-2.0 (Large/Giant are CC-BY-NC - not listed). Verified 2026-12-10."},
    {"id": "depth-da3-mono", "pass": "depth",
     "name": "Depth Anything 3 Mono Large",
     "repo": "depth-anything/DA3MONO-LARGE", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Single-image DA3 depth, Apache-2.0 weights. Verified 2026-12-10."},
    {"id": "lotus-depth", "pass": "depth", "name": "Lotus Depth D v1.1",
     "repo": "jingheya/lotus-depth-d-v1-1", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Diffusion dense-prediction depth (single-step). Verified 2026-12-10."},
    {"id": "lotus-normal", "pass": "normal", "name": "Lotus Normal D v1.1",
     "repo": "jingheya/lotus-normal-d-v1-1", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Aligned surface normals; Apache-2.0 alternative to Marigold RAIL. Verified 2026-12-10."},
    {"id": "alpha-ben2", "pass": "alpha", "name": "BEN2 Base (hair matting)",
     "repo": "PramaLLC/BEN2", "profile": "gpu",
     "license": "MIT (base model)", "wired": False, "media": "video+image",
     "notes": "Confidence-guided matting, strong hair edges. "
              "Verified 2026-12-10."},
    {"id": "normalcrafter", "pass": "normal", "name": "NormalCrafter",
     "repo": "Yanrui95/NormalCrafter", "profile": "gpu",
     "license": "MIT (repo)", "wired": True, "media": "video",
     "notes": "Video normals, ~20GB VRAM, GPU-only."},
    {"id": "depth-da3-base", "pass": "depth",
     "name": "Depth Anything 3 Base",
     "repo": "depth-anything/DA3-BASE", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video+image",
     "notes": "DA3 any-view base (0.12B, depth + camera pose); the "
              "strongest Apache-2.0 any-view checkpoint - Large/Giant "
              "are CC-BY-NC and stay excluded. Verified 2026-12-12."},
    {"id": "depth-da3-metric", "pass": "depth",
     "name": "Depth Anything 3 Metric Large",
     "repo": "depth-anything/DA3METRIC-LARGE", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Metric depth (0.35B): canonical depth x focal_px/300 "
              "= metres, so wiring needs a focal/FOV input. Largest "
              "Apache-2.0 DA3 checkpoint. Verified 2026-12-12."},
    {"id": "iid-lighting", "pass": "basecolor+shading",
     "name": "Marigold IID Lighting v1.1",
     "repo": "prs-eth/marigold-iid-lighting-v1-1", "profile": "gpu",
     "license": "CreativeML Open RAIL++-M", "wired": False,
     "media": "video+image",
     "notes": "Albedo + diffuse shading + non-diffuse residual "
              "(I = A*S + R) - the shading companion to the wired IID "
              "Appearance model. Verified 2026-12-12."},
    {"id": "alpha-birefnet-hr-matting", "pass": "alpha",
     "name": "BiRefNet HR-matting (2048)",
     "repo": "ZhengPeng7/BiRefNet_HR-matting", "profile": "gpu",
     "license": "MIT", "wired": False, "media": "video+image",
     "notes": "Trained at 2048x2048 for high-resolution matting with "
              "transparency; candidate above the wired 1024 quality "
              "matte, needs a VRAM check before wiring. "
              "Verified 2026-12-12."},
    {"id": "moge3", "pass": "depth+normal",
     "name": "MoGe-3 ViT-L (metric depth+normal)",
     "repo": "microsoft/moge-3-vitl", "profile": "gpu",
     "license": "CC-BY-NC-SA-4.0 weights (non-commercial); code MIT",
     "wired": False, "media": "image",
     "notes": "Fine-detail successor to MoGe-2 (370M, sparse "
              "refinement) but non-commercial weights and no macOS "
              "(FlexGEMM/Triton) - listed so the licence is seen "
              "before anyone reaches for it. Verified 2026-12-12."},
    {"id": "normal-stablenormal", "pass": "normal",
     "name": "StableNormal v0.1 (stable + sharp normals)",
     "repo": "Stable-X/stable-normal-v0-1", "profile": "gpu",
     "license": "Apache-2.0; Stable Diffusion 2 base "
                "CreativeML Open RAIL++-M",
     "wired": False, "media": "video+image",
     "notes": "Deterministic coarse-to-fine diffusion normals "
              "(SIGGRAPH Asia 2024), sharper than Marigold in the "
              "paper's benchmarks; needs its own pipeline package "
              "(trust_remote_code) so it stays unwired until "
              "benchmarked on a user clip. Repo + Apache-2.0 badge "
              "verified 2026-12-13; SD2 base keeps RAIL restrictions."},
    {"id": "depth-mapanything", "pass": "depth",
     "name": "MapAnything (Apache-2.0 variant, metric depth+pose)",
     "repo": "facebook/map-anything-apache", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video+image",
     "notes": "Feed-forward metric depth + camera pose/intrinsics "
              "from one or many views (Meta/CMU). ONLY this "
              "-apache checkpoint is Apache-2.0 (trained on the "
              "commercially usable data subset); the default "
              "facebook/map-anything checkpoint the upstream "
              "README loads first is CC-BY-NC-4.0 - never wire "
              "that repo. Needs the mapanything package; unwired "
              "until benchmarked against DA3 on a user clip. "
              "Official repo + HF card verified 2026-12-14."},
    {"id": "moge3-vitg", "pass": "depth+normal",
     "name": "MoGe-3 ViT-G (metric depth+normal, 1.25B)",
     "repo": "microsoft/moge-3-vitg", "profile": "gpu",
     "license": "CC-BY-NC-SA-4.0 weights (non-commercial); code MIT",
     "wired": False, "media": "image",
     "notes": "Largest MoGe-3 checkpoint (1.25B vs ViT-L 370M) "
              "but the same non-commercial weights terms and no "
              "macOS - listed so the licence is seen before "
              "anyone reaches for the bigger model. Official "
              "microsoft/MoGe licence section + HF card verified "
              "2026-12-14."},
    {"id": "alpha-sam2", "pass": "alpha",
     "name": "SAM 2.1 Hiera Large (promptable video mask)",
     "repo": "facebook/sam2.1-hiera-large", "profile": "gpu",
     "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Promptable segmentation with streaming-memory "
              "propagation through video - the temporally "
              "consistent alpha candidate with permissive "
              "checkpoint terms (MatAnyone is S-Lab "
              "non-commercial, RVM is GPL-3.0). Output is a hard "
              "mask, not a soft matte, and it needs a point/box "
              "prompt, so wiring means a prompt UI plus trimap "
              "refinement of the mask edge; unwired until that "
              "exists and it is benchmarked on a user clip. "
              "Official HF card + facebookresearch/sam2 licence "
              "section (checkpoints Apache-2.0) verified "
              "2026-12-15."},
    {"id": "alpha-vitmatte", "pass": "alpha",
     "name": "ViTMatte Base (trimap matting refinement)",
     "repo": "hustvl/vitmatte-base-composition-1k",
     "profile": "gpu",
     "license": "Apache-2.0 weights; Composition-1k "
                "(Adobe Deep Image Matting) training data "
                "non-commercial terms",
     "wired": False, "media": "video+image",
     "notes": "Soft-alpha refinement from image + trimap "
              "(0 background / 0.5 unknown / 1 foreground): the "
              "edge stage a coarse BiRefNet or SAM 2 mask lacks "
              "for hair and semi-transparency. HF lists the "
              "weights Apache-2.0, but Composition-1k is built "
              "from Adobe's Deep Image Matting dataset, whose "
              "terms restrict trained models to non-commercial "
              "use - listed so that caveat is seen before "
              "anyone wires it into a commercial default. "
              "Official HF card verified 2026-12-15."},
    {"id": "alpha-modnet", "pass": "alpha",
     "name": "MODNet (ONNX, real-time portrait matting)",
     "repo": "Xenova/modnet", "profile": "lite",
     "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Trimap-free portrait matting, ~26 MB ONNX, "
              "real-time on CPU - a lite-profile alpha option "
              "for people shots only; it degrades on general "
              "subjects where BiRefNet stays the default. "
              "Official ZHKKKe/MODNet releases code, models and "
              "demos under Apache-2.0; this repo is the ONNX "
              "export. Verified 2026-12-15."},
    {"id": "iid-material-anything",
     "pass": "basecolor+roughness+metallic",
     "name": "Material Anything estimator (albedo/roughness/metallic/bump)",
     "repo": "xanderhuang/material_estimator", "profile": "gpu",
     "license": "Apache-2.0; Stable Diffusion 2.1 base "
                "CreativeML Open RAIL++-M",
     "wired": False, "media": "image",
     "notes": "Triple-head diffusion material estimator "
              "(CVPR 2025): albedo + roughness + metallic + bump "
              "per view, the closest Apache-2.0-tagged rival to "
              "the wired Marigold IID Appearance model. It is "
              "object/mesh-centric, not footage-native: each view "
              "also takes a normal map, an illumination-confidence "
              "mask and a text prompt, and it was trained on "
              "rendered Objaverse objects (Material3D), so wiring "
              "needs those inputs synthesised from AMVFX passes "
              "plus a user-clip benchmark against Marigold IID "
              "before it can displace it. HF card tags the "
              "weights Apache-2.0 and the official "
              "3DTopia/MaterialAnything repo is Apache-2.0; the "
              "SD2.1 backbone keeps RAIL restrictions, so this "
              "classifies restricted, not permissive. Repo + "
              "licence verified 2026-12-16."},
    {"id": "depth-normal-tipsv2", "pass": "depth+normal",
     "name": "TIPSv2 L/14 DPT (depth+normals, one pass)",
     "repo": "google/tipsv2-l14-dpt", "profile": "gpu",
     "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Google DPT heads on the frozen TIPSv2 L/14 "
              "backbone: depth + surface normals (+ ADE20K "
              "segmentation) in one forward pass, Apache-2.0 "
              "weights - a permissive rival to the wired "
              "Depth Anything V2 Small + derived/Marigold "
              "normals. Caveats before wiring: the depth and "
              "normal heads were trained on NYU Depth V2 only "
              "(indoor scenes), so generalisation to AMV/anime "
              "footage is unproven and needs a user-clip "
              "benchmark against the incumbents; loading needs "
              "trust_remote_code; and this repo holds the heads "
              "only - the google/tipsv2-l14 backbone is loaded "
              "automatically from its own repo, so Install "
              "fetches the heads and the first run fetches the "
              "backbone. A smaller B/14 DPT variant exists. "
              "Official HF card verified 2026-12-17."},
    {"id": "depth-normal-basecolor-marigold2",
     "pass": "depth+normal+basecolor",
     "name": "Marigold V2 (depth/normals/albedo LoRAs)",
     "repo": "huawei-bayerlab/marigold-v2-0", "profile": "gpu",
     "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Diffusion-transformer successor to the wired "
              "Marigold v1.1 models (SIGGRAPH Asia 2026): "
              "affine-invariant depth, camera-space normals and "
              "linear albedo checkpoints, all Apache-2.0 - unlike "
              "the v1.1 RAIL terms. Caveats before wiring: this "
              "repo holds rank-128 LoRA adapters + fine-tuned VAE "
              "decoders only (~17 GB), so the 20B "
              "Qwen/Qwen-Image-Edit-2509 base (also Apache-2.0) "
              "must be fetched separately and Install alone is "
              "not a runnable model; inference needs ~17 GB VRAM "
              "at 1024px (29 GB at 2048px); albedo only, no "
              "roughness/metallic head, so it cannot replace "
              "Marigold IID alone; per-frame, no temporal "
              "consistency. Needs a user-clip benchmark against "
              "DA2-Small depth / Marigold normals / IID albedo "
              "before wiring. Official HF card verified "
              "2026-12-18."},
    {"id": "pbr-comfy-tatami",
     "pass": "basecolor+normal+roughness+ao",
     "name": "Comfy Tatami (texture PBR LoRAs, incl. AO)",
     "repo": "Comfy-Org/Comfy-Tatami", "profile": "gpu",
     "license": "Apache-2.0", "wired": False,
     "media": "image",
     "notes": "Five Apache-2.0 LoRAs (basecolor, normal, "
              "height, roughness, ambient occlusion) fine-tuned "
              "from Marigold V2 on Qwen-Image-Edit-2509 - the "
              "first catalogued model that predicts a real AO "
              "map instead of AMVFX's depth-derived "
              "approximation. Caveats: trained on top-down "
              "renders of flat materials (Quixel Megascans + "
              "MatSynth), so it expects a texture image, not "
              "footage; no metallic map; normal-map green "
              "convention is disputed (announcement DirectX "
              "wording vs a hands-on OpenGL green-up test, "
              "2026-12-25) and must be settled before wiring; "
              "and the LoRAs need the "
              "Qwen base plus Marigold V2 conditioning "
              "embeddings/VAEs, so Install alone is not "
              "runnable. A texture-mode candidate, unwired until "
              "benchmarked on a user texture. Official HF card "
              "verified 2026-12-18."},
    {"id": "alpha-ben3", "pass": "alpha",
     "name": "BEN3 (multi-hypothesis background removal)",
     "repo": "PramaLLC/BEN3", "profile": "gpu",
     "license": "MIT; DINOv3 License (bundled encoder)",
     "wired": False, "media": "video+image",
     "notes": "Successor to BEN2: DINOv3 ViT-B/16 encoder + "
              "DPT decoder generating candidate masks with a "
              "learned quality head, image + video in one "
              "465 MB checkpoint. Caveats before wiring: the "
              "open release is the multi-hypothesis generator "
              "only - the proprietary fusion/refinement stage "
              "behind the vendor's headline benchmark numbers "
              "is not included, so those numbers do not "
              "describe this checkpoint; and the bundled "
              "DINOv3 encoder carries Meta's DINOv3 License "
              "(commercial use allowed, but use bans and "
              "same-terms redistribution - restricted, not "
              "plain MIT). Needs a user-clip benchmark of the "
              "open checkpoint against BiRefNet/BEN2 before "
              "wiring. Official HF card + PramaLLC/BEN3 repo "
              "verified 2026-12-19."},
    {"id": "alpha-pixelmatte", "pass": "alpha",
     "name": "PixelMatte (trimap matting, pixel-space DiT)",
     "repo": "WhiteYC/PixelMatte", "profile": "gpu",
     "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "High-fidelity trimap matting in one forward "
              "pass, no VAE: image + trimap (0 background / "
              "255 foreground / in-between unknown) to a "
              "soft alpha, the refinement stage a coarse "
              "BiRefNet/SAM 2 mask lacks - and unlike "
              "ViTMatte, Apache-2.0 weights with no "
              "non-commercial training-data caveat found. "
              "Caveats: two large checkpoints in subfolders "
              "(HiDream-8B at 2048px short side, PRX-7B at "
              "1024px, bf16), so Install fetches both and "
              "wiring must pick one; needs the pixelmatte "
              "package from the authors' repo plus a trimap "
              "synthesised from the coarse alpha; per-frame, "
              "no temporal consistency. Unwired until "
              "benchmarked on a user clip against BiRefNet "
              "HR-matting. Official HF card + paper "
              "verified 2026-12-19."},
    {"id": "depth-distill-any-depth", "pass": "depth",
     "name": "Distill-Any-Depth Small (ONNX)",
     "repo": "Neogenics1987/distill-any-depth-small-onnx",
     "profile": "lite", "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Cross-context distillation of Depth Anything V2 + "
              "GenPercept (CVPR 2026 Findings): the paper reports "
              "sharper boundaries and less pseudo-label noise than "
              "the wired DA2 Small at the same size class, and "
              "this community ONNX export (~101 MB) matches the "
              "lite pipeline's shape. Caveats: the export is not "
              "from the authors (official weights are "
              "xingyang1/Distill-Any-Depth, Apache-2.0), so wiring "
              "needs the export checked against the official "
              "checkpoint plus a user-clip benchmark against DA2 "
              "Small; per-frame, no temporal consistency. Repo + "
              "licence verified 2026-12-20."},
    {"id": "depth-loft", "pass": "depth",
     "name": "LoFT (video depth + camera pose)",
     "repo": "HorizonRobotics/LoFT", "profile": "gpu",
     "license": "Apache-2.0; DINOv3 License (bundled encoder)",
     "wired": False, "media": "video",
     "notes": "Looped foundation transformer for ordered video "
              "(Dec 2026): temporally consistent per-frame depth "
              "+ confidence, camera pose/FOV and a point cloud "
              "from one 514M checkpoint (~2.1 GB), the "
              "permissive-leaning rival to the unwired Video "
              "Depth Anything / DA3 any-view models. Caveats: "
              "built on DINOv3 features, so the bundled encoder "
              "keeps it restricted, not plain Apache-2.0; no "
              "normal head; preprocessing caps frames near "
              "512x512-equivalent area, below AMVFX pass "
              "resolution; needs the loft package and a user-clip "
              "benchmark before wiring. Official HF card + repo "
              "verified 2026-12-20."},
    {"id": "alpha-sam31", "pass": "alpha",
     "name": "SAM 3.1 (concept-promptable video mask)",
     "repo": "facebook/sam3.1", "profile": "gpu",
     "license": "SAM License (Meta)", "wired": False,
     "media": "video+image",
     "notes": "Successor to the catalogued SAM 2.1: text/exemplar "
              "concept prompts find every matching instance and "
              "Object Multiplex tracks up to 16 objects per pass "
              "through video - the strongest temporally "
              "consistent alpha candidate. Caveats: unlike SAM "
              "2.1's Apache-2.0, weights are under Meta's SAM "
              "License (commercial use allowed with use bans and "
              "same-terms redistribution - restricted) and the "
              "repo is gated, so Install fails with the "
              "accept-licence message until the licence is "
              "accepted on Hugging Face and the user signs in; "
              "output is a hard mask, not a soft matte, so "
              "wiring still means a prompt UI plus trimap "
              "refinement. Official HF card verified 2026-12-20."},
    {"id": "depth-normal-vigeo11", "pass": "depth+normal",
     "name": "ViGeo 1.1 (video depth+normals)",
     "repo": "pkqbajng/ViGeo1.1", "profile": "gpu",
     "license": "CC-BY-NC-4.0 (non-commercial)", "wired": False,
     "media": "video+image",
     "notes": "Feed-forward video geometry (2026): temporally "
              "consistent depth, surface normals, point maps and "
              "camera pose in one model, beating the wired "
              "NormalCrafter on the paper's HAMMER/Sintel normal "
              "benchmarks. Listed so the licence is seen before "
              "anyone reaches for it: weights are CC-BY-NC-4.0 "
              "(non-commercial) and the single checkpoint is "
              "~5.0 GB, so it can never be a commercial default; "
              "the v1 card also flagged a known loss-implementation "
              "issue (pose/distant-region artefacts). Official HF "
              "card + paper verified 2026-12-20."},
    {"id": "depth-normal-tipsv2-onnx", "pass": "depth+normal",
     "name": "TIPSv2 L/14 DPT ONNX (depth+normals, one pass)",
     "repo": "christianengel/tipsv2-l14-dpt-ONNX",
     "profile": "gpu", "license": "Apache-2.0",
     "wired": False, "media": "video+image",
     "notes": "Community ONNX export of the catalogued "
              "google/tipsv2-l14-dpt (Apache-2.0): depth + "
              "surface normals (+ ADE20K segmentation) in one "
              "448x448 forward pass, and it removes that "
              "entry's two loading caveats - no "
              "trust_remote_code and no separate backbone "
              "fetch, the whole model is in the graph. The "
              "exporter reports parity against the PyTorch "
              "FP32 reference (depth/normals r=1.000000, "
              "fp16 file 879.7 MB, ~3.3 s/image CPU on a "
              "Ryzen 9 5950X; those numbers are the "
              "exporter's, not AMVFX-measured). Caveats "
              "before wiring: the NYU-Depth-V2-only training "
              "of the heads still applies, so AMV/anime "
              "generalisation is unproven; fixed 448x448 "
              "input is below AMVFX pass resolution; and a "
              "community export must be checked against the "
              "official checkpoint plus benchmarked on a "
              "user clip against DA2 Small depth / Marigold "
              "normals. HF card verified 2026-12-21."},
    {"id": "alpha-birefnet-matting", "pass": "alpha",
     "name": "BiRefNet-matting 1024 (soft alpha)",
     "repo": "ZhengPeng7/BiRefNet-matting", "profile": "gpu",
     "license": "MIT", "wired": False,
     "media": "video+image",
     "notes": "The 1024px matting sibling of the wired "
              "BiRefNet 1024 and the catalogued HR-matting "
              "2048: trained for soft alpha (hair, fur, "
              "partially transparent edges) rather than a "
              "hard dichotomous mask. An independent "
              "Dec 2026 AIM-500 comparison (strangelab's "
              "FP16 conversion of this checkpoint, MIT) "
              "measured lower soft-edge error than the "
              "general BiRefNet blueprint file on animals "
              "and mixed-opacity objects, but worse on "
              "portraits - so it complements, not replaces, "
              "the wired alpha. Caveats before wiring: "
              "safetensors + trust_remote_code loading (no "
              "official ONNX), per-frame with no temporal "
              "consistency, and it needs a user-clip "
              "benchmark against BiRefNet 1024 / HR-matting. "
              "Official HF card (MIT) + comparison verified "
              "2026-12-21."},
    {"id": "pbr-spellcast3d-metallic-rough",
     "pass": "roughness+metallic",
     "name": "Spellcast3D roughness+metallic (Qwen-Image 2.1 LoRA)",
     "repo": "IgorAherne/spellcast3d-marigold-metallic-rough-qwen-image-2.1",
     "profile": "gpu",
     "license": "Qwen Research License Agreement (non-commercial; "
                "cannot be plugged into a commercial tool)",
     "wired": False, "media": "image",
     "notes": "Dec 2026 Marigold-V2-recipe LoRA + fine-tuned VAE "
              "decoder on Qwen-Image 2.1 Turbo: roughness (R) and "
              "metallic (G) from one lit picture in one pass - "
              "exactly the metallic head Marigold V2 and Comfy "
              "Tatami lack. Listed so the licence is seen before "
              "anyone reaches for it: the card states the model "
              "cannot be resold, lent or plugged into a "
              "commercial tool (renders may be used "
              "commercially), so it can never be an AMVFX "
              "default. Also object-centric (single objects on "
              "black, up to 1024px, background unsupervised, "
              "per-picture levels drift), and it needs the "
              "Qwen-Image 2.1 base fetched separately. Author "
              "validation (200 held-out pictures): roughness "
              "MAE 0.098, metallic MAE 0.112 - the author's "
              "numbers, not AMVFX-measured. Official HF card "
              "verified 2026-12-22."},
    {"id": "pbr-ubisoft-chord",
     "pass": "basecolor+normal+roughness+metallic",
     "name": "Ubisoft CHORD (texture PBR estimation)",
     "repo": "Ubisoft/ubisoft-laforge-chord", "profile": "gpu",
     "license": "Ubisoft Machine Learning License "
                "(Research-Only - Copyleft; non-commercial)",
     "wired": False, "media": "image",
     "notes": "SIGGRAPH Asia 2025 chain-of-rendering "
              "decomposition: basecolor, normal, height, "
              "roughness and metalness from one generated/flat "
              "texture image - the texture-mode rival to the "
              "catalogued Comfy Tatami, with the metalness "
              "Tatami skips. Listed so the licence is seen "
              "before anyone reaches for it: research-only "
              "copyleft, commercial use prohibited, and the "
              "checkpoint is gated (agree terms + sign in), so "
              "Install fails until that is done on Hugging "
              "Face and it can never be a commercial default. "
              "Texture input, not footage. Official HF card + "
              "Ubisoft La Forge page verified 2026-12-22."},
    {"id": "iid-rgb-to-x",
     "pass": "basecolor+normal+roughness+metallic",
     "name": "RGB-to-X (Adobe intrinsic decomposition)",
     "repo": "zheng95z/rgb-to-x", "profile": "gpu",
     "license": "Adobe Research License (noncommercial "
                "research purposes only)",
     "wired": False, "media": "image",
     "notes": "SIGGRAPH 2024 material- and lighting-aware "
              "diffusion decomposition (Adobe Research): "
              "albedo, normal, roughness, metallicity and "
              "irradiance from one image, interior-scene "
              "domain - a rival shape to the wired Marigold "
              "IID Appearance model. Listed so the licence is "
              "seen before anyone reaches for it: the LICENSE "
              "in the repo grants noncommercial research "
              "purposes only and excludes development of "
              "commercial products, so it can never be an "
              "AMVFX default. Caveats: NVIDIA-only environment "
              "per the official repo, and the released "
              "checkpoint predicts roughness/metallicity "
              "separately from the paper's combined checkpoint "
              "(lost, per the authors), so paper metallicity "
              "numbers do not describe this download. Official "
              "HF repo LICENSE + authors' repo verified "
              "2026-12-22."},
    {"id": "iid-prism-flux",
     "pass": "basecolor+normal+depth+roughness+metallic",
     "name": "PRISM-Flux (unified RGBX decomposition, 4B)",
     "repo": "adirik/prism-flux2-klein-4B", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Dec 2026 open-source adaptation of PRISM on the "
              "Apache-2.0 FLUX.2-klein-base-4B: one 4B "
              "rectified-flow DiT decomposes a photo (RGB->X) "
              "into pixel-aligned albedo, normal, depth, "
              "irradiance, roughness and metallic - the first "
              "catalogued Apache-2.0 model covering the "
              "roughness+metallic head Marigold V2 and Comfy "
              "Tatami lack, without the non-commercial terms "
              "of Spellcast3D/CHORD/RGB-to-X. Caveats before "
              "wiring: it is an adaptation, not the original "
              "PRISM weights, and the card publishes no "
              "training data, benchmark, VRAM or resolution "
              "limits (example: 688x512, 30 steps; zero "
              "downloads when checked), so quality on AMV/anime "
              "footage is unproven; it needs the authors' "
              "diffsynth pipeline from GitHub, not stock "
              "diffusers; no AO, specular or alpha head; "
              "per-frame, no temporal consistency. Unwired "
              "until benchmarked on a user clip against the "
              "wired Marigold IID Appearance + normals. "
              "Official HF card verified 2026-12-23."},
    {"id": "alpha-ltx-alpha-gen", "pass": "alpha",
     "name": "LTX-2.5 Alpha Gen IC-LoRA (video matte, beta)",
     "repo": "Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen",
     "profile": "gpu",
     "license": "LTX-2.x Community License (gated; revenue cap)",
     "wired": False, "media": "video",
     "notes": "In-context LoRA on the 22B LTX-2.5 distilled "
              "base: frame-aligned grayscale alpha matte from "
              "ordinary RGB video with no green screen, mask "
              "or prompt, holding soft detail (hair, smoke, "
              "glass, water) per Lightricks - the temporally "
              "consistent soft-matte shape the wired per-frame "
              "BiRefNet lacks. Listed with its terms in front: "
              "weights are gated under the LTX-2.x Community "
              "License (free commercially only under the "
              "revenue cap, use bans and a non-compete in the "
              "agreement), so Install fails until the terms "
              "are accepted on Hugging Face and the user signs "
              "in, and the 22B base plus text encoder/VAEs are "
              "fetched separately (secondary reports put the "
              "full stack near 66 GiB - unverified). Beta; no "
              "prompt or mask means no subject choice when "
              "several candidates share the frame (secondary "
              "user report). Unwired until benchmarked on a "
              "user clip against BiRefNet 1024/HR-matting. "
              "Official LTX model page + HF listing verified "
              "2026-12-23."},
    {"id": "iid-mike0021-pbr-lora",
     "pass": "basecolor+roughness+metallic",
     "name": "Mike0021 PBR LoRA for Qwen-Image-Edit-2511",
     "repo": "Mike0021/qwen-image-edit-2511-pbr-lora",
     "profile": "gpu", "license": "Apache-2.0", "wired": False,
     "media": "image",
     "notes": "Instruction LoRA on the Apache-2.0 "
              "Qwen-Image-Edit-2511 base: one prompt each for "
              "albedo, roughness and metallic at 768px, best "
              "with the Apache-2.0 Lightning 4-step LoRA. "
              "Licence held as an unverified lead Dec 22-23 "
              "while the official card fetch was rate-limited; "
              "verified Apache-2.0 on the official card "
              "2026-12-24. Unlike PRISM-Flux it publishes a "
              "benchmark: 42 HDRI-lit views of 14 Khronos glTF "
              "assets with exact ground truth, v2 albedo "
              "si-RMSE 0.108 / roughness MAE 0.218 / metallic "
              "MAE 0.255 vs the wired Marigold IID Appearance "
              "0.133 / 0.192 / 0.444 - metallic far better, "
              "roughness worse, author-run on object views, "
              "not AMV/anime footage. Trained on 16,860 "
              "synthetic Blender views (MatSynth CC0/CC-BY + "
              "Poly Haven CC0 HDRIs); three passes per frame, "
              "no normal/depth/AO/alpha head, no temporal "
              "consistency. Unwired until benchmarked on a "
              "user clip against Marigold IID. Official HF "
              "card verified 2026-12-24."},
    {"id": "alpha-omnisam-fusion-head", "pass": "alpha",
     "name": "OmniSAM Alpha Fusion Head (needs BEN3 + SAM 3.1)",
     "repo": "StudioYebisu-ship-it/OmniSAM", "profile": "gpu",
     "license": "Apache-2.0 head; SAM License + DINOv3 License "
                "upstream (restricted)",
     "wired": False, "media": "video+image",
     "notes": "4.6M-parameter matting head (Dec 2026) that "
              "refines a coarse mask into alpha + straight "
              "foreground RGB from BEN3 decoder features, with "
              "a ConvGRU temporal state for video. The head "
              "weights alone are Apache-2.0, but it is not "
              "standalone: it needs BEN3 features (MIT code, "
              "DINOv3-licence encoder) and a coarse mask, and "
              "the full OmniSAM pipeline adds SAM 3.1 (SAM "
              "License, gated) and Molmo3, with GPL-3.0 "
              "pipeline code - listed so that licence stack "
              "is seen before anyone treats the Apache head "
              "as a permissive alpha backend. No published "
              "benchmark against BiRefNet/BEN3 alone found. "
              "Unwired. Official HF card verified "
              "2026-12-24."},
    {"id": "alpha-pp-mattingv2-human-onnx", "pass": "alpha",
     "name": "PP-MattingV2 human matting (ONNX, lite)",
     "repo": "t04glovern/ppmattingv2-human-onnx",
     "profile": "lite", "license": "Apache-2.0", "wired": False,
     "media": "video+image",
     "notes": "Community ONNX export (Dec 2026, opset 11, "
              "dynamic HxW) of PaddleSeg's unchanged "
              "PP-MattingV2 STDC1 human-matting weights: soft "
              "person alpha on CPU at 288px short side for "
              "video, 512 for stills - a possible lite-profile "
              "soft-alpha option where the wired BiRefNet 512 "
              "is a hard-ish general cutout. Human-only: no "
              "objects, animals or anime characters proven, "
              "and no benchmark vs BiRefNet-matting "
              "published. Exporter documents source zip "
              "sha256 and CPU checks at three sizes. Unwired "
              "until benchmarked on a user clip. Official HF "
              "card verified 2026-12-24."},
]

PROFILE_MODELS = {
    "lite": ["depth", "alpha"],
    "gpu": ["depth", "alpha", "alpha-quality", "normals", "iid"],
}
GPU_DEPS = ["torch", "diffusers", "transformers", "accelerate",
            "safetensors"]


def catalog_entry(model_id):
    for entry in CATALOG:
        if entry["id"] == model_id:
            return entry
    return None


def commercial_use(entry):
    """Commercial-use class of a catalog entry's *weights*.

    "yes" (permissive), "restricted" (usable with use restrictions,
    e.g. Open RAIL), "non-commercial", or "unknown" (no licence
    stated - silence is not permission). Derived from the licence
    string the catalog carries, which must describe the weights -
    MoGe-2 was listed as plain "MIT" (its code licence) while its
    weights are CC-BY-NC-SA-4.0, so a wired entry must never land
    in the non-commercial class (pinned by tests).

    Permissive is a whitelist, not the default: an unrecognised
    licence ("Proprietary", "All rights reserved", a house licence
    nobody here has read) used to classify "yes" merely for not
    containing a non-commercial marker.
    """
    lic = entry.get("license") if isinstance(entry, dict) else None
    if isinstance(lic, (list, tuple)):
        # HF cardData can carry a licence list; joined with ";"
        # (all of them apply) the strictest marker below wins.
        lic = "; ".join(str(x) for x in lic if x)
    lic = str(lic or "").strip().lower()
    if not lic or lic in ("other", "unknown", "none"):
        # No stated licence is not permission: discovery cards for
        # repos like MatAnyone carry no licence tag at all while
        # their weights are non-commercial, so never read silence
        # as commercial-safe.
        return "unknown"
    squashed = lic.replace(" ", "-")
    # A clean SPDX "X OR Y" dual licence lets the user pick the
    # permissive side; "X; Y" / "X AND Y" means both apply.
    if " or " in lic and ";" not in lic and " and " not in lic:
        sides = [commercial_use({"license": side})
                 for side in lic.split(" or ")]
        if "yes" in sides:
            return "yes"
        if "restricted" in sides:
            return "restricted"
        return "non-commercial" if "non-commercial" in sides \
            else "unknown"
    if any(marker in squashed for marker in (
            "non-commercial", "noncommercial", "cc-by-nc",
            "research-only", "research-use-only", "s-lab",
            "apple-machine-learning-research", "academic-only",
            # Adobe Research License (RGB<->X weights): grants
            # "noncommercial research purposes only" without ever
            # spelling "non-commercial" in its name, so it read
            # as "unknown" instead of non-commercial.
            "adobe-research", "research-purposes-only",
            # NVIDIA Source Code License (original
            # DiffusionRenderer / StyleGAN-class weights): its
            # use limitation is non-commercial research or
            # evaluation only, again without spelling that in
            # the licence name, so it read "unknown". Distinct
            # from the NVIDIA Open Model License below, which
            # is commercially usable with conditions.
            "nvidia-source-code",
            # Qwen Research License Agreement (Qwen-Image-2.1
            # class weights): non-commercial research/evaluation
            # only, commercial use needs a separate licence -
            # the name alone read "unknown". Distinct from the
            # Apache-2.0 Qwen-Image-Edit-2509 base Marigold V2
            # and Comfy Tatami build on.
            "qwen-research")):
        return "non-commercial"
    if "rail" in lic or "cc-by-nd" in squashed \
            or any(marker in squashed for marker in (
                "gpl", "mpl-", "epl-", "cddl",
                # Share-alike (pure CC-BY-SA; the NC variant is
                # caught above): commercial, but derivatives must
                # carry the same licence - the "cc-by-" permissive
                # marker below used to read it as plain "yes".
                "cc-by-sa",
                # NVIDIA Open Model License (Cosmos weights):
                # commercially usable, but revocable, with
                # attribution + "Built on NVIDIA Cosmos" duties.
                # It classified "unknown", which hid that it is
                # usable-with-conditions rather than unread.
                "nvidia-open-model",
                # Stability AI Community License (SVD/SF3D-class
                # weights): free commercially only under a revenue
                # cap, enterprise licence above it.
                "stability-ai-community",
                "stability-community",
                # DINOv3 License (Meta encoder inside BEN3 /
                # BiRefNet-V2 checkpoints): commercial use is
                # allowed, but with use bans (military/nuclear/
                # espionage/weapons), same-terms redistribution
                # and research acknowledgement - a checkpoint
                # tagged plain "MIT" that bundles the encoder
                # used to read "yes" (or "unknown" for the
                # licence name alone).
                "dinov3",
                # LTX-2.x Community License (Lightricks video
                # weights/LoRAs): free commercially only under
                # a $10M annual-revenue cap, paid licence above
                # it - same shape as the Stability cap above.
                "ltx-community", "ltx-2.x-community",
                "ltx-2-community",
                # SAM License (Meta SAM 3 / 3.1 weights): unlike
                # SAM 2's Apache-2.0, commercial use is allowed
                # only with use bans (military/weapons/ITAR),
                # same-terms redistribution and gated download -
                # it classified "unknown", hiding that it is
                # usable-with-conditions.
                "sam-license")):
        # RAIL use restrictions, no-derivatives, copyleft,
        # share-alike, house licences with conditions: usable
        # commercially only under conditions worth flagging.
        return "restricted"
    # Word-boundary match for the short names: a substring test
    # read "limited use" / "permit" as MIT.
    if re.search(r"(?<![a-z])(mit|bsd|isc|cc0|zlib|unlicense|"
                 r"wtfpl)(?![a-z])", squashed) or any(
            marker in squashed for marker in (
                "apache", "cc-by-", "public-domain", "boost")):
        # Note: HF's "openrail++" licence tag never reaches here -
        # the "rail" check above classifies it restricted first.
        return "yes"
    if squashed in ("cc-by", "cc-by-4.0", "cc-by-3.0"):
        return "yes"
    return "unknown"


def hf_cache_dir():
    """The cache huggingface_hub actually uses.

    Mirrors hub resolution exactly - HF_HUB_CACHE, else HF_HOME/hub,
    else $XDG_CACHE_HOME/huggingface/hub, else ~/.cache/huggingface/hub,
    with ``~`` expanded. The old version ignored XDG_CACHE_HOME and
    left a literal ``~`` in HF_HOME, so on such machines installed
    models read as missing, Remove removed nothing, and Generate
    re-downloaded models that were already on disk.
    """
    hub = os.environ.get("HF_HUB_CACHE")
    if hub:
        return os.path.expanduser(hub)
    home = os.environ.get("HF_HOME")
    if home:
        return os.path.join(os.path.expanduser(home), "hub")
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = os.path.expanduser(xdg) if xdg else os.path.join(
        os.path.expanduser("~"), ".cache")
    return os.path.join(base, "huggingface", "hub")


def _fmt_bytes(nbytes):
    if nbytes >= 1073741824:
        return f"{nbytes / 1073741824:.2f} GB"
    if nbytes >= 1048576:
        return f"{nbytes / 1048576:.0f} MB"
    return f"{max(1, round(nbytes / 1024))} KB"


def _incomplete_blobs(folder):
    """Interrupted downloads in ``blobs/``: (active, stale) lists.

    huggingface_hub writes ``blobs/<sha>.<etag>.incomplete`` while
    downloading - never inside ``snapshots/`` - so scanning snapshots
    alone missed every real interrupted download. An incomplete file
    whose finished blob also exists is a stale leftover (the download
    completed via another path): reclaimable disk, not a partial
    install. Only an incomplete with no finished blob is partial.
    """
    active, stale = [], []
    blobs = os.path.join(folder, "blobs")
    try:
        names = os.listdir(blobs)
    except OSError:
        return active, stale
    for name in names:
        if not name.endswith(".incomplete"):
            continue
        path = os.path.join(blobs, name)
        try:
            nbytes = os.path.getsize(path)
        except OSError:
            continue
        finished = os.path.join(blobs, name.split(".", 1)[0])
        try:
            done = os.path.isfile(finished) \
                and os.path.getsize(finished) > 0
        except OSError:
            done = False
        (stale if done else active).append((path, nbytes))
    return active, stale


_REPO_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
_REPO_RE = re.compile(rf"^{_REPO_SEGMENT}(/{_REPO_SEGMENT})?$")


def validate_repo_id(repo):
    """A Hugging Face repo id: ``owner/name`` (or a legacy bare name).

    Anything else - spaces, ``..``, extra slashes, a URL - is rejected
    before it can reach a filesystem path or an API URL.
    """
    repo = str(repo or "").strip()
    if not _REPO_RE.match(repo) or ".." in repo:
        raise ValueError(
            f"bad model repo {repo!r} - expected a Hugging Face "
            "repo id like 'owner/model-name'")
    return repo


def _count(value):
    """A non-negative finite count from an API payload, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(value)


_WEIGHT_EXTS = (".onnx", ".onnx_data", ".safetensors", ".bin",
                ".pth", ".pt", ".ckpt", ".gguf", ".npz", ".h5",
                ".msgpack")


def _repo_folder(repo, cache_dir=None):
    return os.path.join(cache_dir or hf_cache_dir(),
                        "models--" + repo.replace("/", "--"))


def _folder_entry(folder):
    """What sits at a model's cache-folder path.

    Returns (kind, target): "missing" (nothing there), "dir" (a real
    folder), "link" (a symlink/junction to a folder - moving models
    to a bigger drive and linking back is a common setup), or
    "blocking" (a broken link, a link to a file, or a stray file:
    reads as not-downloaded yet blocks every install). ``target`` is
    the resolved link destination, else "".
    """
    if os.path.islink(folder):
        target = os.path.realpath(folder)
        return ("link", target) if os.path.isdir(folder) \
            else ("blocking", target)
    if os.path.isdir(folder):
        return "dir", ""
    if os.path.lexists(folder):
        return "blocking", ""
    return "missing", ""


def _blocking_detail(folder, target):
    if target:
        return (f"a broken link at {folder} (pointing at {target}, "
                "which does not exist) blocks this model's folder - "
                "Repair clears it and downloads, Remove clears it "
                "only")
    return (f"a file at {folder} blocks this model's folder - "
            "Repair clears it and downloads, Remove clears it only")


# Written into the repo cache folder at install time: the repo file
# list Hugging Face reported, so completeness can be checked offline
# forever after. One weight file is NOT a whole model - an interrupted
# snapshot_download leaves the first files with no .incomplete blob
# for the files that never started (ONNX graph without its external
# data, Marigold with 1 of many safetensors), and that used to read
# "installed" until Generate failed inside the model loader.
_EXPECTED_MARKER = ".amvfx-expected.json"


def _safe_relpaths(files):
    """Repo-relative file paths safe to look for inside a snapshot.

    Normalises "./a", "a//b" and "a/./b" to the path the snapshot
    walk reports (they used to never match, so a complete install
    read as missing those files forever) and refuses drive-letter
    / trailing-slash entries, which are not repo files."""
    out = []
    if not isinstance(files, list):
        return out
    for name in files[:10000]:
        if not isinstance(name, str) or not name \
                or name.startswith(("/", "\\")) or "\\" in name \
                or ".." in name.split("/") or name.endswith("/") \
                or re.match(r"^[A-Za-z]:", name):
            continue
        parts = [part for part in name.split("/")
                 if part not in ("", ".")]
        if not parts:
            continue
        clean = "/".join(parts)
        if clean not in out:
            out.append(clean)
    return out


def _load_expected(folder, repo=None):
    """Expected repo files recorded at install, or None (legacy).

    A marker naming a DIFFERENT repo (folder copied/renamed from
    another model, cache shared between checkouts) is not evidence
    about this repo: it used to verify completeness against the
    other model's file list."""
    try:
        with open(os.path.join(folder, _EXPECTED_MARKER),
                  encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if repo is not None and data.get("repo") not in (None, repo):
        return None
    files = _safe_relpaths(data.get("files"))
    return files or None


def _write_expected(folder, repo, files):
    files = _safe_relpaths(files)
    if not files:
        return False
    tmp = os.path.join(folder, _EXPECTED_MARKER + f".tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"repo": repo, "files": files}, fh)
        os.replace(tmp, os.path.join(folder, _EXPECTED_MARKER))
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _missing_from_snapshots(present_by_rev, expected):
    """Expected files missing from the most-complete single snapshot.

    Files split across revision snapshots never combine: the loader
    reads one snapshot, so one snapshot must hold everything.
    """
    if not expected:
        return []
    best = min(
        (sorted(set(expected) - present)
         for present in present_by_rev.values()),
        key=len, default=sorted(expected))
    return best


def model_state(repo, cache_dir=None):
    """Truthful install state for one repo in the HF cache.

    ``installed`` requires real weight files: a snapshot holding only
    README/config (an interrupted download), a ``.incomplete`` blob,
    a zero-byte weight, or a snapshot link whose blob was deleted is
    ``partial`` - generating on it would fail, so it must never read
    as installed. ``missing`` means nothing usable is on disk.
    ``cache_dir`` overrides the HF cache location (workspace report /
    benchmark / tests); default is the cache huggingface_hub uses.
    """
    try:
        repo = validate_repo_id(repo)
    except ValueError:
        return {"state": "missing", "installed": False, "size_bytes": 0,
                "files": 0, "weight_files": 0, "detail": "bad repo id",
                "incomplete_files": 0, "incomplete_bytes": 0,
                "stale_incomplete_files": 0,
                "stale_incomplete_bytes": 0,
                "completeness_verified": False, "expected_files": 0,
                "missing_files": [], "linked_target": ""}
    folder = _repo_folder(repo, cache_dir)
    entry_kind, linked_target = _folder_entry(folder)
    snapshots = os.path.join(folder, "snapshots")
    active_inc, stale_inc = _incomplete_blobs(folder)
    incomplete_bytes = sum(n for _p, n in active_inc)
    stale_bytes = sum(n for _p, n in stale_inc)
    files = weights = incomplete = broken = 0
    expected = _load_expected(folder, repo)
    size = 0
    seen = set()
    present_by_rev = {}
    if os.path.isdir(snapshots):
        for root, _dirs, names in os.walk(snapshots):
            for name in names:
                path = os.path.join(root, name)
                if name.endswith(".incomplete"):
                    incomplete += 1
                    continue
                if name.endswith(".lock"):
                    continue
                is_weight = name.lower().endswith(_WEIGHT_EXTS)
                # isfile follows symlinks: a snapshot link whose blob
                # was deleted is broken, not installed.
                if not os.path.isfile(path):
                    if is_weight or os.path.islink(path):
                        broken += 1
                    continue
                try:
                    nbytes = os.path.getsize(path)
                except OSError:
                    broken += 1
                    continue
                files += 1
                if nbytes > 0 or not name.lower().endswith(".json"):
                    # A zero-byte config.json is as broken as a
                    # zero-byte weight (the loader cannot parse
                    # it); it used to count as present, so
                    # completeness verified against it. Other
                    # zero-byte repo files (__init__.py, .gitkeep)
                    # are legitimate and still count.
                    rel = os.path.relpath(path, snapshots)
                    rev, _sep, inner = rel.partition(os.sep)
                    present_by_rev.setdefault(rev, set()).add(
                        inner.replace(os.sep, "/"))
                real = os.path.realpath(path)
                if real not in seen:  # snapshots share blobs
                    seen.add(real)
                    size += nbytes
                if is_weight:
                    if nbytes > 0:
                        weights += 1
                    else:
                        broken += 1  # zero-byte placeholder weight
                elif nbytes == 0 and name.lower().endswith(".json") \
                        and expected and (
                        os.path.relpath(path, snapshots)
                        .partition(os.sep)[2].replace(os.sep, "/")
                        in expected):
                    broken += 1  # zero-byte expected config
    incomplete += len(active_inc)
    missing = _missing_from_snapshots(present_by_rev, expected)
    if weights and not incomplete and not broken and not missing:
        state = "installed"
        detail = f"{weights} weight file(s) on disk"
        detail += ("; completeness verified against the repo file "
                   "list" if expected else
                   "; completeness not verified - Reinstall / verify "
                   "checks every repo file")
    elif files or incomplete or broken or stale_inc or missing:
        reasons = []
        if missing:
            shown = ", ".join(missing[:3]) + (
                f" +{len(missing) - 3} more" if len(missing) > 3
                else "")
            reasons.append(
                f"missing {len(missing)} of {len(expected)} repo "
                f"file(s): {shown}")
        if not weights:
            reasons.append("no weight files yet")
        if incomplete:
            reasons.append(
                f"{incomplete} incomplete download(s)"
                + (f" ({_fmt_bytes(incomplete_bytes)} downloaded)"
                   if incomplete_bytes else ""))
        if broken:
            reasons.append(f"{broken} broken/empty file(s)")
        state = "partial"
        detail = "partial download: " + ", ".join(reasons) \
            + " - Repair resumes it"
    else:
        state, detail = "missing", "not downloaded"
    if entry_kind == "blocking":
        # Not plain "missing": the entry at the folder path makes
        # Install/Repair fail, and the desktop only offers Remove
        # for non-missing models - so this must read partial, with
        # the fix named, or the model is stuck with no way out.
        state = "partial"
        detail = _blocking_detail(folder, linked_target)
    elif entry_kind == "link":
        detail += f"; folder is a link to {linked_target}"
    if stale_inc:
        detail += (f"; {len(stale_inc)} stale incomplete file(s) "
                   f"({_fmt_bytes(stale_bytes)}) can be cleaned up")
    return {"state": state, "installed": state == "installed",
            "size_bytes": size, "files": files,
            "weight_files": weights, "detail": detail,
            "incomplete_files": incomplete,
            "incomplete_bytes": incomplete_bytes,
            "stale_incomplete_files": len(stale_inc),
            "stale_incomplete_bytes": stale_bytes,
            "completeness_verified": bool(expected) and not missing,
            "expected_files": len(expected) if expected else 0,
            "missing_files": missing,
            "linked_target": linked_target}


def _missing_expected(repo, expected):
    """Expected repo files absent from every single snapshot."""
    expected = _safe_relpaths(expected)
    if not expected:
        return []
    snapshots = os.path.join(_repo_folder(repo), "snapshots")
    present_by_rev = {}
    try:
        revs = os.listdir(snapshots)
    except OSError:
        revs = []
    for rev in revs:
        present = set()
        for name in expected:
            path = os.path.join(snapshots, rev, *name.split("/"))
            try:
                if os.path.isfile(path) and (
                        os.path.getsize(path) > 0
                        or not (name.lower().endswith(_WEIGHT_EXTS)
                                or name.lower().endswith(".json"))):
                    present.add(name)
            except OSError:
                pass
        present_by_rev[rev] = present
    return _missing_from_snapshots(present_by_rev, expected)


def is_installed(repo, cache_dir=None):
    return model_state(repo, cache_dir=cache_dir)["installed"]


def library(cache_dir=None):
    out = []
    for entry in CATALOG:
        item = dict(entry)
        item["commercial"] = commercial_use(entry)
        item.update(model_state(entry["repo"], cache_dir=cache_dir))
        out.append(item)
    return out


def profile_readiness():
    """Per-profile readiness: ready only when every model is whole."""
    out = {}
    for profile, ids in PROFILE_MODELS.items():
        missing, partial, installed = [], [], []
        for mid in ids:
            state = model_state(catalog_entry(mid)["repo"])["state"]
            if state == "missing":
                missing.append(mid)
            elif state == "partial":
                partial.append(mid)
            else:
                installed.append(mid)
        # required/installed/total feed the Models tab readiness
        # bars (bundle 11): the bar counts whole models only, so a
        # partial never paints as ready.
        out[profile] = {"ready": not missing and not partial,
                        "missing": missing, "partial": partial,
                        "required": list(ids),
                        "installed": installed,
                        "total": len(ids)}
    out["gpu"]["deps_missing"] = gpu_deps_missing()
    out["gpu"]["ready"] = out["gpu"]["ready"] \
        and not out["gpu"]["deps_missing"]
    return out


def remove_model(model_id_or_repo, progress=None):
    """Delete one model's cache folder - and nothing else.

    The target is derived from the validated repo id inside the HF
    cache, so a crafted id cannot reach outside it. Other models,
    settings and presets are untouched.
    """
    import shutil
    entry = catalog_entry(model_id_or_repo)
    repo = entry["repo"] if entry else validate_repo_id(model_id_or_repo)
    folder = _repo_folder(repo)
    cache = os.path.abspath(hf_cache_dir())
    if os.path.dirname(os.path.abspath(folder)) != cache:
        raise ValueError(f"refusing to remove outside the model "
                         f"cache: {folder}")
    kind, target = _folder_entry(folder)
    if kind == "missing":
        return {"repo": repo, "removed": False, "freed_bytes": 0,
                "detail": "not downloaded - nothing to remove"}
    if kind == "blocking":
        # A broken link / stray file at the folder path: removing
        # that single entry is the whole job (it blocked installs
        # while reading as "not downloaded").
        freed = 0 if target else os.lstat(folder).st_size
        os.remove(folder)
        detail = ("removed the broken link blocking "
                  f"{folder}" if target else
                  f"removed the file blocking {folder}")
        if progress:
            progress(f"Removed {repo}", 1.0)
        return {"repo": repo, "removed": True,
                "freed_bytes": freed, "detail": detail}
    delete_root, detail = folder, f"removed {folder}"
    if kind == "link":
        # rmtree refuses a symlink outright, so a model moved to
        # another drive and linked back could never be removed.
        # Delete the linked folder only when it is recognisably a
        # model cache folder (blobs/ or snapshots/ inside) and is
        # not an ancestor of the cache itself - a link pointing at
        # e.g. Documents must refuse, deleting nothing.
        cache_real = os.path.realpath(cache)
        try:
            contains_cache = os.path.commonpath(
                [target, cache_real]) == target
        except ValueError:
            contains_cache = False
        hf_shaped = any(os.path.isdir(os.path.join(target, sub))
                        for sub in ("blobs", "snapshots"))
        # A link pointing at ANOTHER model's folder inside the
        # cache is HF-shaped and passed the checks above, so
        # Remove deleted that other model and reported it as this
        # one. A legitimate moved-model link points outside the
        # cache (or at its own folder).
        inside_cache = os.path.dirname(target) == cache_real \
            and target != os.path.join(cache_real,
                                       os.path.basename(folder))
        if contains_cache or not hf_shaped or inside_cache:
            raise ValueError(
                f"refusing to remove {repo}: its cache folder is a "
                f"link to {target}, which is not a model cache "
                "folder (no blobs/ or snapshots/ inside) - nothing "
                "was deleted; remove the link or the folder "
                "manually if that is really the model")
        delete_root = target
        detail = f"removed linked model folder {target} and its link"
    # Freed = bytes actually inside this folder. lstat, never stat:
    # snapshot/blob symlinks can point into a shared content-addressed
    # store outside the folder, and following them claimed gigabytes
    # freed that Remove never deletes. Real blobs inside the folder
    # are walked in blobs/ and counted once (inode dedupe).
    freed, seen = 0, set()
    for root, _dirs, names in os.walk(delete_root):
        for name in names:
            path = os.path.join(root, name)
            if os.path.islink(path):
                continue
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if (st.st_dev, st.st_ino) not in seen:
                seen.add((st.st_dev, st.st_ino))
                freed += st.st_size
    if progress:
        progress(f"Removing {repo}…", 0.5)
    shutil.rmtree(delete_root)
    if kind == "link":
        os.remove(folder)
    if progress:
        progress(f"Removed {repo}", 1.0)
    return {"repo": repo, "removed": True, "freed_bytes": freed,
            "detail": detail}


def prune_stale_incomplete(model_id_or_repo, progress=None):
    """Delete stale ``.incomplete`` leftovers - and nothing else.

    Only incomplete files whose finished blob already exists are
    removed; an active partial download (no finished blob) is kept
    so Repair can still resume it. Installed weights, snapshots,
    settings and other models are untouched.
    """
    entry = catalog_entry(model_id_or_repo)
    repo = entry["repo"] if entry else validate_repo_id(model_id_or_repo)
    folder = _repo_folder(repo)
    cache = os.path.abspath(hf_cache_dir())
    if os.path.dirname(os.path.abspath(folder)) != cache:
        raise ValueError(f"refusing to clean outside the model "
                         f"cache: {folder}")
    kind, target = _folder_entry(folder)
    if kind == "link":
        # Prune follows the link and deletes inside the target:
        # a link at e.g. Documents (with a blobs/ folder of its
        # own) or at another model's cache folder must refuse,
        # exactly as Remove does.
        cache_real = os.path.realpath(cache)
        hf_shaped = any(os.path.isdir(os.path.join(target, sub))
                        for sub in ("blobs", "snapshots"))
        inside_cache = os.path.dirname(target) == cache_real \
            and target != os.path.join(cache_real,
                                       os.path.basename(folder))
        if not hf_shaped or inside_cache:
            raise ValueError(
                f"refusing to clean {repo}: its cache folder is "
                f"a link to {target}, which is not this model's "
                "cache folder - nothing was deleted")
    _active, stale = _incomplete_blobs(folder)
    freed = 0
    removed = 0
    failed = 0
    for path, nbytes in stale:
        try:
            os.remove(path)
            freed += nbytes
            removed += 1
        except OSError:
            # Locked/read-only stale file (common on Windows while
            # another process holds it): it stays on disk, so it
            # must not be counted as cleaned -- the old code
            # reported every stale file removed and the Clean up
            # button came straight back with no explanation.
            failed += 1
    if failed and not removed:
        raise RuntimeError(
            f"could not remove {failed} stale incomplete file(s) "
            f"for {repo} - they may be locked by another process "
            f"or read-only; close anything using the model cache "
            f"and try Clean up again.")
    if progress:
        progress(f"Cleaned {removed} stale incomplete file(s) "
                 f"for {repo}"
                 + (f"; {failed} could not be removed (locked or "
                    f"read-only)" if failed else ""), 1.0)
    return {"repo": repo, "removed_files": removed,
            "failed_files": failed, "freed_bytes": freed}


def _card_licence(card):
    """Licence string from an HF cardData dict, or None.

    House licences are declared as ``license: other`` plus a
    ``license_name`` (dinov3-license, ltx-2.x-community-license):
    reading only ``license`` threw the real name away, so those
    repos classified "unknown" even though their terms are known
    and classifiable. A real licence beside a name keeps both -
    all of them apply.
    """
    if not isinstance(card, dict):
        return None
    licence = card.get("license")
    if isinstance(licence, (list, tuple)):
        licence = "; ".join(str(x) for x in licence if x) or None
    elif not isinstance(licence, str):
        licence = None
    name = card.get("license_name")
    name = name.strip() if isinstance(name, str) else None
    if name:
        if not licence or licence.strip().lower() in (
                "other", "unknown", "none"):
            return name
        if name.lower() not in licence.lower():
            return f"{licence}; {name}"
    return licence


def verify_repo(repo, timeout=20):
    """Check the HF repo exists and is downloadable before installing."""
    repo = validate_repo_id(repo)
    url = "https://huggingface.co/api/models/" + urllib.parse.quote(
        repo, safe="/") + "?blobs=true"
    req = urllib.request.Request(url, headers={"User-Agent": "AMVFX"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        raise RuntimeError(f"model repo {repo} not reachable: {exc}")
    if not isinstance(data, dict):
        raise RuntimeError(
            f"model repo {repo}: unexpected Hugging Face response")
    if data.get("gated"):
        raise RuntimeError(
            f"{repo} is gated on Hugging Face - accept its licence "
            "there and sign in (huggingface-cli login) first.")
    if data.get("private"):
        raise RuntimeError(
            f"{repo} is private on Hugging Face - sign in with an "
            "account that has access (huggingface-cli login) first.")
    raw_siblings = data.get("siblings")
    siblings = _safe_relpaths(
        [item["rfilename"] for item in raw_siblings
         if isinstance(item, dict)
         and isinstance(item.get("rfilename"), str)]
        if isinstance(raw_siblings, list) else [])
    if not siblings:
        raise RuntimeError(
            f"{repo} has no downloadable files on Hugging Face - "
            "it cannot be installed as a model.")
    if not any(name.lower().endswith(_WEIGHT_EXTS)
               for name in siblings):
        raise RuntimeError(
            f"{repo} has no model weight files "
            f"({', '.join(_WEIGHT_EXTS)}) on Hugging Face - "
            "installing it would never produce a usable model.")
    licence = _card_licence(data.get("cardData"))
    sizes = {}
    if isinstance(raw_siblings, list):
        for item in raw_siblings:
            if not isinstance(item, dict):
                continue
            name = item.get("rfilename")
            size = _count(item.get("size"))
            if size is None and isinstance(item.get("lfs"), dict):
                size = _count(item["lfs"].get("size"))
            if isinstance(name, str) and size is not None:
                sizes[name] = size
    return {"repo": repo, "files": siblings, "sizes": sizes,
            "total_bytes": sum(sizes.values()) or None,
            "downloads": _count(data.get("downloads")),
            "license": licence}


def _check_cancel(cancel_event, where):
    if cancel_event is not None and cancel_event.is_set():
        from .pipeline import CancelledError
        raise CancelledError(f"model install cancelled at {where}")


def _folder_bytes(folder):
    total, seen = 0, set()
    for root, _dirs, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            try:
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                total += os.path.getsize(path)
            except OSError:
                continue
    return total


def _download_repo(repo, info, verb, progress=None,
                   cancel_event=None):
    """Download file-by-file with byte progress + real cancel.

    hf_hub_download per file: progress reports downloaded/total
    bytes (sizes from the HF API) and a watcher polls the cache
    folder so a single large weight file still moves the bar.
    Cancel is honoured between files (and named as such); the
    partial stays partial for Repair. Falls back to
    snapshot_download when hf_hub_download is unavailable.
    """
    import threading
    import time
    try:
        from huggingface_hub import hf_hub_download
    except Exception:
        hf_hub_download = None
    files = info["files"]
    sizes = info.get("sizes") or {}
    total = info.get("total_bytes") or sum(sizes.values()) or None
    folder = _repo_folder(repo)
    base_bytes = _folder_bytes(folder)
    stop = threading.Event()

    def report(done_files):
        if not progress:
            return
        if total:
            got = max(0, _folder_bytes(folder) - 0)
            frac = min(0.95, 0.2 + 0.75 * min(1.0, got / total))
            progress(
                f"{verb} {repo}: {_fmt_bytes(min(got, total))} / "
                f"{_fmt_bytes(total)} "
                f"({done_files}/{len(files)} files)", frac)
        else:
            progress(
                f"{verb} {repo}: {done_files}/{len(files)} files",
                0.2 + 0.75 * done_files / max(1, len(files)))

    def watcher():
        while not stop.wait(0.5):
            report(0)

    thread = None
    if progress and total:
        thread = threading.Thread(target=watcher, daemon=True)
        thread.start()
    try:
        if hf_hub_download is None:
            from huggingface_hub import snapshot_download
            return snapshot_download(repo)
        path = folder
        for i, name in enumerate(files):
            _check_cancel(
                cancel_event,
                f"file {i + 1}/{len(files)} ({name}) - the "
                "partial download stays in the cache for Repair")
            got = hf_hub_download(repo, name)
            path = os.path.dirname(got) if got else folder
            report(i + 1)
        return path
    finally:
        stop.set()
        if thread is not None:
            thread.join(timeout=2)


def install_model(model_id_or_repo, progress=None, force=False,
                  cancel_event=None):
    """Install, repair a partial download, or (force) re-verify.

    A partial download is never short-circuited as "already
    installed": snapshot_download resumes/repairs it. ``force``
    re-checks even a whole install against the repo (the desktop
    Reinstall / verify button used to do nothing at all).
    """
    _check_cancel(cancel_event, "install start")
    entry = catalog_entry(model_id_or_repo)
    repo = entry["repo"] if entry else validate_repo_id(model_id_or_repo)
    if progress:
        progress(f"Verifying {repo} on Hugging Face…", 0.05)
    info = verify_repo(repo)
    before = model_state(repo)
    # Completeness against the live repo file list, not just "some
    # weight exists": a legacy partial (graph without external data,
    # no marker, no .incomplete) repairs instead of short-circuiting.
    missing_before = _missing_expected(repo, info["files"])
    if before["installed"] and not missing_before and not force:
        recorded = _write_expected(_repo_folder(repo), repo,
                                   info["files"])
        if progress:
            progress(f"{repo} already installed", 1.0)
        return {"repo": repo, "installed": True, "already": True,
                "state": "installed",
                "completeness_verified": bool(info["files"]),
                "expected_recorded": recorded}
    verb = ("Repairing" if before["state"] == "partial"
            or missing_before
            else "Re-verifying" if force else "Downloading")
    if progress:
        progress(f"{verb} {repo} ({len(info['files'])} files)…", 0.2)
    # snapshot_download has no cancel hook: a transfer already in
    # progress finishes, then this checkpoint stops before the
    # install is recorded complete. Partial files stay in the
    # cache and Repair resumes them.
    _check_cancel(cancel_event, "download start")
    folder = _repo_folder(repo)
    kind, target = _folder_entry(folder)
    if kind == "blocking":
        # snapshot_download cannot create the repo folder while a
        # broken link / stray file sits at its path; clear that
        # single blocking entry (never a real folder or a working
        # link to one) so Repair actually repairs.
        if progress:
            progress(f"Clearing the entry blocking {folder}…", 0.25)
        os.remove(folder)
    # Record the expected file list BEFORE downloading: a cancel
    # or crash mid-download then reads partial (missing files),
    # never installed (v0.315.2).
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError:
        pass
    _write_expected(folder, repo, info["files"])
    path = _download_repo(repo, info, verb, progress=progress,
                          cancel_event=cancel_event)
    _check_cancel(cancel_event, "download finish")
    missing_after = _missing_expected(repo, info["files"])
    if missing_after:
        shown = ", ".join(missing_after[:3]) + (
            f" +{len(missing_after) - 3} more"
            if len(missing_after) > 3 else "")
        raise RuntimeError(
            f"{repo} download finished but {len(missing_after)} repo "
            f"file(s) are still missing: {shown} - check disk space "
            "and try Repair again.")
    recorded = _write_expected(_repo_folder(repo), repo, info["files"])
    after = model_state(repo)
    if not after["installed"]:
        raise RuntimeError(
            f"{repo} download finished but is still "
            f"{after['state']} ({after['detail']}) - check disk "
            "space and try Repair again.")
    if progress:
        progress(f"Installed {repo}", 1.0)
    return {"repo": repo, "installed": True, "path": path,
            "state": "installed",
            "completeness_verified": bool(info["files"]),
            "expected_recorded": recorded,
            "repaired": before["state"] == "partial"
            or bool(missing_before)}


def missing_for_profile(profile):
    if profile not in PROFILE_MODELS:
        raise ValueError(
            f"unknown profile {profile!r} - expected one of "
            + ", ".join(sorted(PROFILE_MODELS)))
    return [catalog_entry(mid) for mid in PROFILE_MODELS[profile]
            if not is_installed(catalog_entry(mid)["repo"])]


def gpu_deps_missing():
    # find_spec, not __import__: importing torch+diffusers just
    # to check presence made cold /api/status take ~15s even for
    # lite users (simulation audit, 2026-12-19).
    import importlib.util
    missing = []
    for dep in GPU_DEPS:
        try:
            if importlib.util.find_spec(dep) is None:
                missing.append(dep)
        except Exception:
            missing.append(dep)
    return missing


def ensure_gpu_deps(progress=None, cancel_event=None):
    """Lite install + GPU profile: install torch/diffusers into the venv."""
    _check_cancel(cancel_event, "GPU dependency check")
    missing = gpu_deps_missing()
    if not missing:
        return {"installed": [], "already": True}
    if progress:
        progress("Installing GPU dependencies into the venv: "
                 + ", ".join(missing) + " (one-time, large download)…",
                 0.1)
    req = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "requirements.txt")
    cmd = [sys.executable, "-m", "pip", "install", "-r", req]
    # Popen + poll, not subprocess.run: pip can run for many minutes
    # and the install-profile job advertises Cancel, so a cancel
    # must actually stop pip (the old run() ignored the event for
    # the whole install). The poll also heartbeats elapsed time so
    # a long install never looks like a hang.
    import time
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    started = time.monotonic()
    stderr = ""
    while True:
        try:
            _out, stderr = proc.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                from .pipeline import CancelledError
                raise CancelledError(
                    "GPU dependency install cancelled - pip was "
                    "stopped; run Install GPU profile again to "
                    "resume (pip reuses what it already fetched).")
            if progress:
                progress(
                    "Installing GPU dependencies into the venv: "
                    + ", ".join(missing)
                    + f" (one-time, large download; "
                      f"{int(time.monotonic() - started)}s elapsed)…",
                    0.1)
    if proc.returncode != 0:
        raise RuntimeError(
            "GPU dependency install failed. Run manually: "
            f"{' '.join(cmd)}\n{(stderr or '')[-800:]}")
    if progress:
        progress("GPU dependencies installed", 0.5)
    return {"installed": missing}


_KNOWN_PASSES = ("source", "alpha", "depth", "normal", "basecolor",
                 "roughness", "metallic", "specular", "ao")


def models_needed(profile, passes=None, alpha_quality=False):
    """Catalog ids a generate actually needs for its passes.
    A source-only job needs no models; alpha-only needs no depth.
    An unknown profile/pass raises instead of silently needing
    nothing: ensure_profile_ready("gpuu") used to report success
    with no models installed, and the generate then failed inside
    the model loader."""
    if profile not in PROFILE_MODELS:
        raise ValueError(
            f"unknown profile {profile!r} - expected one of "
            + ", ".join(sorted(PROFILE_MODELS)))
    if passes is None:
        return list(PROFILE_MODELS[profile])
    if isinstance(passes, (str, bytes)) or not isinstance(
            passes, (list, tuple, set, frozenset)):
        raise ValueError(
            f"passes must be a list of pass names, got {passes!r:.60}")
    chosen = set(passes)
    unknown = chosen - set(_KNOWN_PASSES)
    if unknown:
        raise ValueError(
            f"unknown pass(es) {sorted(unknown)!r} - expected "
            f"from {list(_KNOWN_PASSES)}")
    needed = []
    if chosen & {"depth", "ao"} or (profile == "lite"
                                    and "normal" in chosen):
        needed.append("depth")
    if "alpha" in chosen:
        needed.append("alpha-quality" if alpha_quality else "alpha")
    if profile == "gpu":
        if chosen & {"basecolor", "roughness", "metallic",
                     "specular"}:
            needed.append("iid")
        if "normal" in chosen:
            needed.append("normals")
    return [m for m in needed if m in PROFILE_MODELS.get(profile, [])
            or m in ("alpha", "alpha-quality", "depth")]


def ensure_profile_ready(profile, progress=None, cancel_event=None,
                         passes=None, alpha_quality=False,
                         model_ids=None):
    """Auto-install everything a generate needs before it starts —
    only the models its passes use. ``model_ids`` adds the user's
    explicit per-pass model choices (v0.315.1) so a chosen wired
    model is installed before Generate, never silently swapped."""
    _check_cancel(cancel_event, "profile install start")
    needed = models_needed(profile, passes, alpha_quality)
    for mid in model_ids or []:
        if catalog_entry(mid) is None:
            raise ValueError(f"unknown model id {mid!r}")
        if mid not in needed:
            needed.append(mid)
    if profile == "gpu" and needed:
        ensure_gpu_deps(progress, cancel_event=cancel_event)
    missing = [catalog_entry(mid) for mid in needed
               if not is_installed(catalog_entry(mid)["repo"])]
    total = max(1, len(missing))
    for i, entry in enumerate(missing):
        _check_cancel(cancel_event,
                      f"model {i + 1}/{total} of profile install")
        if progress:
            progress(f"Installing model {i + 1}/{total}: "
                     f"{entry['name']}…", 0.05 + 0.2 * i / total)
        base = 0.05 + 0.2 * i / total
        install_model(
            entry["id"], cancel_event=cancel_event,
            progress=(lambda msg, frac, base=base: progress(
                msg, base + 0.2 * frac / total)) if progress else None)
    return {"profile": profile,
            "installed_now": [e["id"] for e in missing]}


def discover(query, limit=20, timeout=20):
    """Online discovery: search Hugging Face for workable pass models."""
    terms = {
        "depth": "depth anything 3", "normal": "lotus normal",
        "ao": "ambient occlusion", "basecolor": "marigold intrinsic",
        "roughness": "marigold iid", "alpha": "birefnet ben2",
        "specular": "marigold iid", "metallic": "marigold iid",
    }
    if isinstance(limit, bool) or not isinstance(
            limit, (int, float)) or not math.isfinite(limit) \
            or int(limit) != limit:
        # "20" / 20.9 used to coerce/truncate silently; the
        # desktop layer already parses its query string to int.
        raise ValueError(f"bad discovery limit {limit!r}")
    limit = max(1, min(int(limit), 100))
    query = str(query or "").strip() or "depth"
    search = terms.get(query.lower(), query)
    url = ("https://huggingface.co/api/models?search="
           + urllib.parse.quote(search)
           + f"&limit={limit}&sort=downloads&direction=-1")
    req = urllib.request.Request(url, headers={"User-Agent": "AMVFX"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        # verify_repo wraps network failure as RuntimeError;
        # discovery leaked the raw URLError/OSError, which the
        # desktop layer does not turn into a clean error card.
        raise RuntimeError(
            f"Hugging Face discovery not reachable: {exc}") from exc
    if not isinstance(data, list):
        raise RuntimeError("unexpected Hugging Face discovery response")
    known = {e["repo"] for e in CATALOG}
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            repo = validate_repo_id(item.get("id", ""))
        except ValueError:
            continue  # not an installable repo id; never offer it
        tags = item.get("tags")
        # ALL licence tags, not just the first: a repo tagged
        # license:mit + license:cc-by-nc-4.0 used to read as
        # plain MIT/commercial-yes.
        licences = [t.split(":", 1)[1] for t in tags
                    if isinstance(t, str)
                    and t.startswith("license:")
                    and t.split(":", 1)[1]] \
            if isinstance(tags, list) else []
        # House licences tag only license:other; the real name
        # (dinov3-license, ltx-2.x-community-license) rides in
        # cardData.license_name when the search payload carries
        # it - without it those cards read "unknown".
        card_licence = _card_licence(item.get("cardData"))
        if card_licence:
            licences = [x for x in licences
                        if x.strip().lower() != "other"]
            for part in card_licence.split("; "):
                if part not in licences:
                    licences.append(part)
        licence = "; ".join(licences) or None
        out.append({
            "repo": repo,
            "downloads": _count(item.get("downloads")),
            "likes": _count(item.get("likes")),
            "pipeline_tag": item.get("pipeline_tag")
            if isinstance(item.get("pipeline_tag"), str) else None,
            "license": licence,
            "commercial": commercial_use({"license": licence}),
            "gated": bool(item.get("gated")),
            "installed": is_installed(repo),
            "in_library": repo in known,
        })
    # One card per repo: duplicate entries in the payload (seen
    # from the HF search API) rendered as twin cards with
    # possibly different licence/installed truth. Keep the
    # highest-downloads entry per repo.
    by_repo = {}
    for item in out:
        prev = by_repo.get(item["repo"])
        if prev is None:
            by_repo[item["repo"]] = item
            continue
        # Merge conservatively: licences from every duplicate
        # apply, gated if any says gated, downloads the max.
        licences = [x for x in (prev["license"], item["license"])
                    if x]
        prev["license"] = "; ".join(dict.fromkeys(
            part for lic in licences for part in lic.split("; "))) \
            or None
        prev["commercial"] = commercial_use(
            {"license": prev["license"]})
        prev["gated"] = prev["gated"] or item["gated"]
        prev["downloads"] = max(prev["downloads"] or 0,
                                item["downloads"] or 0) or None
    out = sorted(by_repo.values(),
                 key=lambda item: item["downloads"] or 0,
                 reverse=True)
    return out


# ---- pass model choice (v0.315.1) ----------------------------------
# Which model produces each pass is a user choice among the models
# actually WIRED into Generate. Catalogue candidates that are not
# wired yet are listed as unavailable with the reason named --
# never selectable, never silently substituted. A wired model that
# is not downloaded is unavailable until downloaded (the inspector
# offers Download; Generate auto-installs a chosen wired model
# exactly like profile models, and provenance names it).
PASS_MODEL_WIRED = {
    "source": [],
    "alpha": ["alpha", "alpha-quality"],
    "depth": ["depth"],
    "normal": ["depth-derived", "normals", "normalcrafter"],
    "basecolor": ["iid"],
    "roughness": ["iid"],
    "metallic": ["iid"],
    "specular": ["iid"],
    "ao": ["depth"],
}
PASS_MODEL_DEFAULTS = {
    "source": "none", "alpha": "alpha", "depth": "depth",
    "normal": "depth-derived", "basecolor": "iid",
    "roughness": "iid", "metallic": "iid", "specular": "iid",
    "ao": "depth",
}
_DERIVED_NOTES = {
    "source": "your original frames - no model",
    "ao": "derived from the depth model below (local "
          "depth-occlusion approximation)",
    "specular": "derived PBR F0 from the IID model's basecolor + "
                "metallic",
    "depth-derived": "derived: screen-space gradient of the "
                     "depth pass (lite profile, no extra model)",
}


def _pass_candidates(pass_name):
    """Catalogue entries claiming this pass (for unavailable rows)."""
    out = []
    for entry in CATALOG:
        tokens = [t.strip() for t in
                  str(entry.get("pass", "")).split("+")]
        if pass_name in tokens:
            out.append(entry)
    return out


def pass_model_options(profile="lite", choices=None,
                       cache_dir=None):
    """Inspector truth per pass: wired options + unavailable rows.

    Each option: id, name, repo, license, commercial, profile,
    size_bytes (on disk; 0 when not downloaded), state
    (installed/partial/missing/derived/none), selectable,
    downloadable, reason (why not selectable, "" when it is),
    selected. ``choices`` is the user's {pass: model_id} map;
    defaults follow the profile (gpu normal = Marigold).
    """
    choices = choices if isinstance(choices, dict) else {}
    defaults = dict(PASS_MODEL_DEFAULTS)
    if profile == "gpu":
        defaults["normal"] = "normals"
    out = {}
    for pass_name, wired_ids in PASS_MODEL_WIRED.items():
        selected = choices.get(pass_name) or defaults[pass_name]
        options = []
        if pass_name == "source":
            options.append({
                "id": "none", "name": "No model (original frames)",
                "repo": "", "license": "", "commercial": "yes",
                "profile": "lite", "size_bytes": 0,
                "state": "none", "installed": True, "wired": True,
                "selectable": True, "downloadable": False,
                "reason": "", "notes": _DERIVED_NOTES["source"],
                "selected": True})
        for mid in wired_ids:
            if mid == "depth-derived":
                options.append({
                    "id": mid,
                    "name": "Depth-derived (no model)",
                    "repo": "", "license": "",
                    "commercial": "yes", "profile": "lite",
                    "size_bytes": 0, "state": "derived",
                    "installed": True, "wired": True,
                    "selectable": True, "downloadable": False,
                    "reason": "",
                    "notes": _DERIVED_NOTES[mid],
                    "selected": selected == mid})
                continue
            entry = catalog_entry(mid)
            state = model_state(entry["repo"], cache_dir=cache_dir)
            reason = ""
            selectable = state["installed"]
            if mid == "normalcrafter":
                # Downloading the weights does not make it run:
                # it needs the upstream clone + CUDA. Name that.
                try:
                    from .backends import NormalCrafterBackend
                    nc_reason = NormalCrafterBackend(
                    ).availability_reason()
                except Exception as exc:
                    nc_reason = f"NormalCrafter unavailable: {exc}"
                if nc_reason:
                    selectable = False
                    reason = nc_reason
            if not selectable and not reason:
                reason = (f"not downloaded ({state['state']}) - "
                          "Download it here or in Library > "
                          "Models, then select it")
            options.append({
                "id": mid, "name": entry["name"],
                "repo": entry["repo"],
                "license": entry.get("license", ""),
                "commercial": commercial_use(entry),
                "profile": entry.get("profile", ""),
                "size_bytes": state["size_bytes"],
                "state": state["state"],
                "installed": state["installed"], "wired": True,
                "selectable": selectable,
                "downloadable": not state["installed"],
                "reason": reason,
                "notes": entry.get("notes", ""),
                "selected": selected == mid})
        wired_set = set(wired_ids)
        for entry in _pass_candidates(pass_name):
            if entry["id"] in wired_set:
                continue
            state = model_state(entry["repo"], cache_dir=cache_dir)
            options.append({
                "id": entry["id"], "name": entry["name"],
                "repo": entry["repo"],
                "license": entry.get("license", ""),
                "commercial": commercial_use(entry),
                "profile": entry.get("profile", ""),
                "size_bytes": state["size_bytes"],
                "state": state["state"],
                "installed": state["installed"], "wired": False,
                "selectable": False,
                "downloadable": not state["installed"],
                "reason": "not wired into Generate yet - "
                          "downloading it does not make it "
                          "selectable for this pass",
                "notes": entry.get("notes", ""),
                "selected": False})
        out[pass_name] = {
            "pass": pass_name, "selected": selected,
            "note": _DERIVED_NOTES.get(pass_name, ""),
            "options": options}
    return out


def validate_model_choices(choices, profile="lite", passes=None):
    """Resolve {pass: model_id} into Generate settings + provenance.

    Returns {choices, alpha_quality (bool|None), normal_backend,
    profile, model_ids, provenance}. Unknown pass/model, a model
    wired for a different pass, or an unwired catalogue model
    raises with the fix named -- a choice never silently falls
    back to a different model than the one picked.
    """
    if choices is None:
        choices = {}
    if not isinstance(choices, dict):
        raise ValueError(
            f"model_choices must be an object {{pass: model_id}}, "
            f"got {choices!r}")
    resolved = {}
    alpha_quality = None
    normal_backend = "auto"
    need_gpu = profile == "gpu"
    model_ids = []
    provenance = {}
    for pass_name, mid in choices.items():
        if pass_name not in PASS_MODEL_WIRED:
            raise ValueError(
                f"unknown pass {pass_name!r} in model_choices - "
                f"expected one of {sorted(PASS_MODEL_WIRED)}")
        if not isinstance(mid, str) or not mid:
            raise ValueError(
                f"model choice for {pass_name!r} must be a model "
                f"id, got {mid!r}")
        allowed = PASS_MODEL_WIRED[pass_name] or ["none"]
        if mid not in allowed:
            entry = catalog_entry(mid)
            if entry is not None and not entry.get("wired"):
                raise ValueError(
                    f"model {mid!r} ({entry['name']}) is not "
                    f"wired into Generate yet, so it cannot "
                    f"produce the {pass_name} pass - choose one "
                    f"of {allowed}")
            raise ValueError(
                f"model {mid!r} cannot produce the {pass_name} "
                f"pass - choose one of {allowed}")
        resolved[pass_name] = mid
        if mid in ("none", "depth-derived"):
            provenance[pass_name] = {
                "id": mid, "name": "derived/no model",
                "repo": "", "license": "", "profile": "lite"}
            continue
        entry = catalog_entry(mid)
        if entry.get("profile") == "gpu":
            need_gpu = True
        if mid not in model_ids:
            model_ids.append(mid)
        state = model_state(entry["repo"])
        provenance[pass_name] = {
            "id": mid, "name": entry["name"], "repo": entry["repo"],
            "license": entry.get("license", ""),
            "commercial": commercial_use(entry),
            "profile": entry.get("profile", ""),
            "installed_at_choice": state["installed"],
            "size_bytes": state["size_bytes"]}
        if pass_name == "alpha":
            alpha_quality = mid == "alpha-quality"
        if pass_name == "normal" and mid == "normalcrafter":
            normal_backend = "normalcrafter"
    return {"choices": resolved,
            "alpha_quality": alpha_quality,
            "normal_backend": normal_backend,
            "profile": "gpu" if need_gpu else profile,
            "model_ids": model_ids,
            "provenance": provenance}


# ---- download manager: verify + disk usage (v0.315.2) ---------------
def verify_model(model_id_or_repo, online=False, progress=None,
                 cancel_event=None):
    """Verify an installed model: completeness + blob hashes.

    HF LFS blobs are named by their SHA-256, so a snapshot file
    resolving to ``blobs/<64-hex>`` can be hash-checked offline.
    Files without a hash-named blob are completeness-checked only
    and counted as such -- the result never claims a hash check
    that did not happen. ``online=True`` also compares against
    the live repo file list.
    """
    import hashlib
    entry = catalog_entry(model_id_or_repo)
    repo = entry["repo"] if entry else validate_repo_id(
        model_id_or_repo)
    state = model_state(repo)
    folder = _repo_folder(repo)
    expected = _load_expected(folder, repo)
    online_files = None
    if online:
        info = verify_repo(repo)
        online_files = info["files"]
        expected = online_files
        _write_expected(folder, repo, expected)
        state = model_state(repo)
    snapshots = os.path.join(folder, "snapshots")
    checked = hash_checked = 0
    mismatches = []
    seen_real = set()
    files = []
    if os.path.isdir(snapshots):
        for root, _dirs, names in os.walk(snapshots):
            for name in names:
                if name.endswith((".incomplete", ".lock")):
                    continue
                files.append(os.path.join(root, name))
    for i, path in enumerate(sorted(files)):
        _check_cancel(cancel_event, "model verify")
        if not os.path.isfile(path):
            continue
        real = os.path.realpath(path)
        if real in seen_real:
            continue
        seen_real.add(real)
        checked += 1
        blob = os.path.basename(real)
        if re.fullmatch(r"[0-9a-f]{64}", blob):
            digest = hashlib.sha256()
            with open(real, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    _check_cancel(cancel_event, "model verify")
                    digest.update(chunk)
            hash_checked += 1
            if digest.hexdigest() != blob:
                rel = os.path.relpath(path, snapshots)
                mismatches.append(
                    rel.partition(os.sep)[2].replace(os.sep, "/")
                    or rel)
        if progress:
            progress(f"Verifying {repo}: {i + 1}/{len(files)} "
                     "files", (i + 1) / max(1, len(files)))
    missing = state["missing_files"]
    ok = state["installed"] and not mismatches and not missing
    if mismatches:
        detail = (f"{len(mismatches)} file(s) fail their SHA-256 "
                  f"hash ({', '.join(mismatches[:3])}) - Repair "
                  "re-downloads them")
    elif not state["installed"]:
        detail = state["detail"]
    elif hash_checked:
        detail = (f"complete; {hash_checked} file(s) SHA-256 "
                  f"verified, {checked - hash_checked} "
                  "completeness-checked only")
    else:
        detail = ("complete against the repo file list; no "
                  "hash-named blobs to SHA-256 check")
    return {"repo": repo, "ok": ok, "state": state["state"],
            "installed": state["installed"],
            "checked_files": checked,
            "hash_checked": hash_checked,
            "hash_mismatches": mismatches,
            "missing_files": missing,
            "completeness_verified":
                state["completeness_verified"] or bool(online_files),
            "size_bytes": state["size_bytes"],
            "detail": detail}


def disk_usage(cache_dir=None):
    """Model-cache disk truth for the Library manager header."""
    import shutil
    cache = cache_dir or hf_cache_dir()
    installed_bytes = partial_bytes = 0
    installed = partial = 0
    for entry in CATALOG:
        state = model_state(entry["repo"], cache_dir=cache_dir)
        if state["state"] == "installed":
            installed += 1
            installed_bytes += state["size_bytes"]
        elif state["state"] == "partial":
            partial += 1
            partial_bytes += state["size_bytes"] + \
                state["incomplete_bytes"]
    free = total = None
    probe = cache
    while probe and not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    try:
        usage = shutil.disk_usage(probe or ".")
        free, total = usage.free, usage.total
    except OSError:
        pass
    return {"cache_dir": cache,
            "installed_count": installed,
            "installed_bytes": installed_bytes,
            "partial_count": partial,
            "partial_bytes": partial_bytes,
            "total_model_bytes": installed_bytes + partial_bytes,
            "disk_free_bytes": free, "disk_total_bytes": total}
