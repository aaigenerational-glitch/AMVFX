# AMVFX model licences

Generated from `amvfx.models_library.CATALOG` -- do not edit by hand.
Regenerate with `python -m amvfx model-licences --write`. Tests fail when
this file (or `docs/models_licences.json`) is stale against the catalog,
or when a wired model is non-commercial, unknown-licence, or restricted
without an explicit acknowledgement.

Commercial classes: `yes` = permissive weights licence; `restricted` =
commercially usable only under the licence's conditions (e.g. Open RAIL
use restrictions); `non-commercial` = weights must not be used
commercially; `unknown` = no licence stated (silence is not permission).
The licence named is the *weights* licence, not the code licence.

Models: 45 (6 wired). Wired gate: OK

| Model | Pass | Repo | Profile | Licence (weights) | Commercial class | Wired |
|---|---|---|---|---|---|---|
| Depth Anything V2 Small (ONNX) (`depth`) | depth | `onnx-community/depth-anything-v2-small` | lite | Apache-2.0 | yes | wired |
| Depth Anything V2 Base (`depth-base`) | depth | `depth-anything/Depth-Anything-V2-Base-hf` | gpu | CC-BY-NC-4.0 (non-commercial) | non-commercial | discoverable (not wired) |
| Video Depth Anything (Small) (`depth-video`) | depth | `depth-anything/Video-Depth-Anything-Small` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| MoGe-2 ViT-L (metric depth+normal) (`moge2`) | depth+normal | `Ruicheng/moge-2-vitl-normal` | gpu | CC-BY-NC-SA-4.0 weights (non-commercial); code MIT | non-commercial | discoverable (not wired) |
| BiRefNet 512 (ONNX) (`alpha`) | alpha | `onnx-community/BiRefNet_512x512-ONNX` | lite | MIT | yes | wired |
| BiRefNet 1024 (ONNX) (`alpha-quality`) | alpha | `onnx-community/BiRefNet-ONNX` | gpu | MIT | yes | wired |
| Marigold Normals v1.1 (`normals`) | normal | `prs-eth/marigold-normals-v1-1` | gpu | CreativeML Open RAIL++-M | restricted | wired |
| Marigold IID Appearance v1.1 (`iid`) | basecolor+roughness+metallic | `prs-eth/marigold-iid-appearance-v1-1` | gpu | CreativeML Open RAIL++-M | restricted | wired |
| Depth Anything 3 Small (`depth-da3-small`) | depth | `depth-anything/DA3-SMALL` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Depth Anything 3 Mono Large (`depth-da3-mono`) | depth | `depth-anything/DA3MONO-LARGE` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Lotus Depth D v1.1 (`lotus-depth`) | depth | `jingheya/lotus-depth-d-v1-1` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Lotus Normal D v1.1 (`lotus-normal`) | normal | `jingheya/lotus-normal-d-v1-1` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| BEN2 Base (hair matting) (`alpha-ben2`) | alpha | `PramaLLC/BEN2` | gpu | MIT (base model) | yes | discoverable (not wired) |
| NormalCrafter (`normalcrafter`) | normal | `Yanrui95/NormalCrafter` | gpu | MIT (repo) | yes | wired |
| Depth Anything 3 Base (`depth-da3-base`) | depth | `depth-anything/DA3-BASE` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Depth Anything 3 Metric Large (`depth-da3-metric`) | depth | `depth-anything/DA3METRIC-LARGE` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Marigold IID Lighting v1.1 (`iid-lighting`) | basecolor+shading | `prs-eth/marigold-iid-lighting-v1-1` | gpu | CreativeML Open RAIL++-M | restricted | discoverable (not wired) |
| BiRefNet HR-matting (2048) (`alpha-birefnet-hr-matting`) | alpha | `ZhengPeng7/BiRefNet_HR-matting` | gpu | MIT | yes | discoverable (not wired) |
| MoGe-3 ViT-L (metric depth+normal) (`moge3`) | depth+normal | `microsoft/moge-3-vitl` | gpu | CC-BY-NC-SA-4.0 weights (non-commercial); code MIT | non-commercial | discoverable (not wired) |
| StableNormal v0.1 (stable + sharp normals) (`normal-stablenormal`) | normal | `Stable-X/stable-normal-v0-1` | gpu | Apache-2.0; Stable Diffusion 2 base CreativeML Open RAIL++-M | restricted | discoverable (not wired) |
| MapAnything (Apache-2.0 variant, metric depth+pose) (`depth-mapanything`) | depth | `facebook/map-anything-apache` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| MoGe-3 ViT-G (metric depth+normal, 1.25B) (`moge3-vitg`) | depth+normal | `microsoft/moge-3-vitg` | gpu | CC-BY-NC-SA-4.0 weights (non-commercial); code MIT | non-commercial | discoverable (not wired) |
| SAM 2.1 Hiera Large (promptable video mask) (`alpha-sam2`) | alpha | `facebook/sam2.1-hiera-large` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| ViTMatte Base (trimap matting refinement) (`alpha-vitmatte`) | alpha | `hustvl/vitmatte-base-composition-1k` | gpu | Apache-2.0 weights; Composition-1k (Adobe Deep Image Matting) training data non-commercial terms | non-commercial | discoverable (not wired) |
| MODNet (ONNX, real-time portrait matting) (`alpha-modnet`) | alpha | `Xenova/modnet` | lite | Apache-2.0 | yes | discoverable (not wired) |
| Material Anything estimator (albedo/roughness/metallic/bump) (`iid-material-anything`) | basecolor+roughness+metallic | `xanderhuang/material_estimator` | gpu | Apache-2.0; Stable Diffusion 2.1 base CreativeML Open RAIL++-M | restricted | discoverable (not wired) |
| TIPSv2 L/14 DPT (depth+normals, one pass) (`depth-normal-tipsv2`) | depth+normal | `google/tipsv2-l14-dpt` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Marigold V2 (depth/normals/albedo LoRAs) (`depth-normal-basecolor-marigold2`) | depth+normal+basecolor | `huawei-bayerlab/marigold-v2-0` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Comfy Tatami (texture PBR LoRAs, incl. AO) (`pbr-comfy-tatami`) | basecolor+normal+roughness+ao | `Comfy-Org/Comfy-Tatami` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| BEN3 (multi-hypothesis background removal) (`alpha-ben3`) | alpha | `PramaLLC/BEN3` | gpu | MIT; DINOv3 License (bundled encoder) | restricted | discoverable (not wired) |
| PixelMatte (trimap matting, pixel-space DiT) (`alpha-pixelmatte`) | alpha | `WhiteYC/PixelMatte` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| Distill-Any-Depth Small (ONNX) (`depth-distill-any-depth`) | depth | `Neogenics1987/distill-any-depth-small-onnx` | lite | Apache-2.0 | yes | discoverable (not wired) |
| LoFT (video depth + camera pose) (`depth-loft`) | depth | `HorizonRobotics/LoFT` | gpu | Apache-2.0; DINOv3 License (bundled encoder) | restricted | discoverable (not wired) |
| SAM 3.1 (concept-promptable video mask) (`alpha-sam31`) | alpha | `facebook/sam3.1` | gpu | SAM License (Meta) | restricted | discoverable (not wired) |
| ViGeo 1.1 (video depth+normals) (`depth-normal-vigeo11`) | depth+normal | `pkqbajng/ViGeo1.1` | gpu | CC-BY-NC-4.0 (non-commercial) | non-commercial | discoverable (not wired) |
| TIPSv2 L/14 DPT ONNX (depth+normals, one pass) (`depth-normal-tipsv2-onnx`) | depth+normal | `christianengel/tipsv2-l14-dpt-ONNX` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| BiRefNet-matting 1024 (soft alpha) (`alpha-birefnet-matting`) | alpha | `ZhengPeng7/BiRefNet-matting` | gpu | MIT | yes | discoverable (not wired) |
| Spellcast3D roughness+metallic (Qwen-Image 2.1 LoRA) (`pbr-spellcast3d-metallic-rough`) | roughness+metallic | `IgorAherne/spellcast3d-marigold-metallic-rough-qwen-image-2.1` | gpu | Qwen Research License Agreement (non-commercial; cannot be plugged into a commercial tool) | non-commercial | discoverable (not wired) |
| Ubisoft CHORD (texture PBR estimation) (`pbr-ubisoft-chord`) | basecolor+normal+roughness+metallic | `Ubisoft/ubisoft-laforge-chord` | gpu | Ubisoft Machine Learning License (Research-Only - Copyleft; non-commercial) | non-commercial | discoverable (not wired) |
| RGB-to-X (Adobe intrinsic decomposition) (`iid-rgb-to-x`) | basecolor+normal+roughness+metallic | `zheng95z/rgb-to-x` | gpu | Adobe Research License (noncommercial research purposes only) | non-commercial | discoverable (not wired) |
| PRISM-Flux (unified RGBX decomposition, 4B) (`iid-prism-flux`) | basecolor+normal+depth+roughness+metallic | `adirik/prism-flux2-klein-4B` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| LTX-2.5 Alpha Gen IC-LoRA (video matte, beta) (`alpha-ltx-alpha-gen`) | alpha | `Lightricks/LTX-2.5-22b-IC-LoRA-Alpha-Gen` | gpu | LTX-2.x Community License (gated; revenue cap) | restricted | discoverable (not wired) |
| Mike0021 PBR LoRA for Qwen-Image-Edit-2511 (`iid-mike0021-pbr-lora`) | basecolor+roughness+metallic | `Mike0021/qwen-image-edit-2511-pbr-lora` | gpu | Apache-2.0 | yes | discoverable (not wired) |
| OmniSAM Alpha Fusion Head (needs BEN3 + SAM 3.1) (`alpha-omnisam-fusion-head`) | alpha | `StudioYebisu-ship-it/OmniSAM` | gpu | Apache-2.0 head; SAM License + DINOv3 License upstream (restricted) | restricted | discoverable (not wired) |
| PP-MattingV2 human matting (ONNX, lite) (`alpha-pp-mattingv2-human-onnx`) | alpha | `t04glovern/ppmattingv2-human-onnx` | lite | Apache-2.0 | yes | discoverable (not wired) |

## Wired restricted models (acknowledged)

- **Marigold Normals v1.1** (`normals`, CreativeML Open RAIL++-M): CreativeML Open RAIL++-M: commercial use is allowed, but the RAIL use restrictions travel with the weights (and outputs must not be used for the prohibited purposes the licence lists). Wired as the gpu-profile normal model since before this manifest; an Apache-2.0 normals replacement (Lotus Normal / TIPSv2 / Marigold V2 in the catalog) still needs a user-clip benchmark before it can displace it.
- **Marigold IID Appearance v1.1** (`iid`, CreativeML Open RAIL++-M): CreativeML Open RAIL++-M: commercial use is allowed, but the RAIL use restrictions travel with the weights (and outputs must not be used for the prohibited purposes the licence lists). Wired as the gpu-profile basecolor/roughness/metallic model since before this manifest; no permissive replacement is benchmarked yet (Material Anything keeps an SD2.1 RAIL base, Marigold V2 has no roughness/metallic head; PRISM-Flux is an Apache-2.0 candidate with no published benchmark, and the Mike0021 PBR LoRA is an Apache-2.0 candidate whose author benchmark beats IID on metallic but not roughness - neither is benchmarked on a user clip yet).
