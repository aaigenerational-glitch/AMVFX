# AMVFX model stack & licenses

AMVFX is an original, clean-room composition of published open-source
models. It contains **no Beeble code, weights or assets** — Beeble's
SwitchLight is proprietary. AMVFX reproduces the *workflow* (footage →
VFX passes) using the models below. Every job writes a `manifest.json`
recording exactly which model (or derivation) produced each pass.

| Pass | AMVFX source | Repo | License | Commercial use |
|---|---|---|---|---|
| Depth | Depth Anything V2 **Small** | `depth-anything/Depth-Anything-V2-Small` via `onnx-community/depth-anything-v2-small` | Apache-2.0 | ✅ (only the Small checkpoint is Apache-2.0 — Base/Large/Giant are CC-BY-NC, so AMVFX does not use them) |
| Alpha | BiRefNet (512 default / 1024 quality) | `ZhengPeng7/BiRefNet` via `onnx-community/BiRefNet_512x512-ONNX` / `BiRefNet-ONNX` | MIT | ✅ |
| Alpha (alt) | Chroma key — classic RGB-distance key + smoothstep ramp + despill, no model (`amvfx/keying.py`, `--alpha-backend chroma`) | — (AMVFX code, MIT) | MIT | ✅ use for footage shot on a green/blue screen; the source pass of a chroma job is the despilled frame |
| Base color, Roughness, Metallic | Marigold IID Appearance v1.1 | `prs-eth/marigold-iid-appearance-v1-1` | CreativeML Open RAIL++-M | ⚠️ allowed with RAIL use restrictions — read the license before commercial deployment |
| Normal (gpu profile) | Marigold Normals v1.1 | `prs-eth/marigold-normals-v1-1` | CreativeML Open RAIL++-M | ⚠️ same as above |
| Normal (video, GPU) | NormalCrafter (ICCV 2025) | `Binyr/NormalCrafter` (GitHub), weights `Yanrui95/NormalCrafter` | Code MIT; weights tagged Apache-2.0 | ⚠️ fine-tuned from Stable Video Diffusion — check Stability AI terms for commercial use. Temporally consistent video normals; needs ~6 GB VRAM at 512px, ~20 GB at 1024×576. Wired as `--normal-backend normalcrafter` (shells to a local clone; GPU-only, not run on the CPU dev box). Note: Beeble does **not** disclose using NormalCrafter — its normals come from its own SwitchLight models. NormalCrafter is the closest free equivalent, and it out-scores Marigold normals in its paper's benchmarks |
| Normal (lite profile) | Derived from the depth pass | — (AMVFX code, MIT) | MIT | ✅ deterministic screen-space gradient |
| Specular | Derived (PBR F0) | — (AMVFX code, MIT) | MIT | ✅ `F0 = mix(0.04, basecolor, metallic)` |
| AO | Derived from the depth pass | — (AMVFX code, MIT) | MIT | ✅ local depth-occlusion approximation |

## Optional / roadmap models (researched, not bundled)

| Model | What it would add | License notes |
|---|---|---|
| MoGe-2 (`Ruicheng/moge-2-vitl-normal`, microsoft/MoGe) | Metric depth + model normals in one fast ViT pass; backend stub included (`MoGeBackend`, not wired into Generate) | ⚠️ Code MIT, **weights CC-BY-NC-SA-4.0 — non-commercial only** (official microsoft/MoGe licence section + HF card, verified 2026-12-12; earlier revisions of this file wrongly said MIT) |
| NVIDIA Cosmos DiffusionRenderer (`nv-tlabs/cosmos-transfer1-diffusion-renderer`) | Single unified video G-buffer model (basecolor, normal, depth, roughness, metallic) + forward relighting — the closest open analogue to SwitchLight | ⚠️ Cosmos weights under the NVIDIA Open Model License (commercially usable, but revocable with attribution + "Built on NVIDIA Cosmos" duties; the earlier SVD-based DiffusionRenderer is under the Nvidia Source Code License + Stability AI Community License). ~28 GB per checkpoint, ~16 GB VRAM image / ~27 GB video — no single HF repo to catalogue, so it stays a documented lead, not a Models-library entry (re-verified 2026-12-16) |
| Video Depth Anything / DepthCrafter | Temporally consistent video depth (replaces per-frame depth + clip-wide normalization) | Check per-checkpoint license |
| NormalCrafter | Temporally consistent video normals | Check license |
| MatAnyone 2 | Memory-propagated video matting (Beeble itself licenses this model for its Background Remover) | NTU S-Lab License 1.0 — non-commercial free, commercial use needs author permission (verified 2026-11-18). **Not a default/commercial-safe alpha backend**; research-only, opt-in non-commercial experiment at most |
| RGB↔X (`zheng95z/rgb-to-x`) | Alternative albedo/roughness/metallic/normals estimator, interior scenes | ❌ Adobe Research License - noncommercial research purposes only (LICENSE file in the HF repo, verified 2026-12-14) - **not used**; Marigold IID remains the basecolor/roughness/metallic source |
| Depth Anything 3 Small / Mono Large (`depth-anything/DA3-SMALL`, `DA3MONO-LARGE`) | Newer depth generation, in Models library (not wired) | Apache-2.0 ✅ verified 2026-12-10 (DA3 Large/Giant are CC-BY-NC — excluded) |
| Lotus Depth/Normal D v1.1 (`jingheya/lotus-*-d-v1-1`) | Diffusion dense depth + aligned normals, in Models library (not wired) | Apache-2.0 ✅ verified 2026-12-10 |
| BEN2 Base (`PramaLLC/BEN2`) | Confidence-guided hair matting, in Models library (not wired) | MIT (base) ✅ verified 2026-12-10; BEN3 skipped (DINOv3-derived weights) |
| BRIA RMBG-2.0 / RMBG-3.0 | Strong alpha models | ❌ CC-BY-NC-4.0 for open weights, commercial use needs a BRIA agreement (official HF cards re-verified 2026-12-14; third-party "Apache-2.0" claims for RMBG-2.0 are wrong) — **not used** |
| Depth Anything 3 Base / Metric Large (`depth-anything/DA3-BASE`, `DA3METRIC-LARGE`) | Strongest Apache-2.0 DA3 checkpoints: any-view depth+pose (Base, 0.12B) and metric depth (Metric Large, 0.35B, metres = canonical x focal_px/300), in Models library (not wired) | Apache-2.0 ✅ verified 2026-12-12 (official repo table + HF cards agree; DA3-LARGE-1.1's HF card conflicts with the repo table, so it stays excluded) |
| Marigold IID Lighting v1.1 (`prs-eth/marigold-iid-lighting-v1-1`) | Albedo + diffuse shading + non-diffuse residual, in Models library (not wired) | CreativeML Open RAIL++-M ⚠️ verified 2026-12-12 |
| BiRefNet HR-matting (`ZhengPeng7/BiRefNet_HR-matting`) | 2048x2048-trained matting, candidate above the wired 1024 quality matte, in Models library (not wired) | MIT ✅ verified 2026-12-12 |
| MoGe-3 ViT-L (`microsoft/moge-3-vitl`) | Fine-detail metric depth+normal successor to MoGe-2, in Models library (not wired) | ⚠️ Weights CC-BY-NC-SA-4.0 non-commercial; no macOS (FlexGEMM/Triton). Verified 2026-12-12 |
| DSINE (surface normals) | Sharp intrinsics-aware normals | ❌ Imperial College licence, non-commercial research only — **not used** (verified 2026-12-12) |
| StableNormal v0.1 (`Stable-X/stable-normal-v0-1`) | Deterministic coarse-to-fine diffusion normals (SIGGRAPH Asia 2024), in Models library (not wired - needs its pipeline package + a benchmark on a user clip before it can displace Marigold/NormalCrafter) | Apache-2.0 (official repo badge) with Stable Diffusion 2 base under CreativeML Open RAIL++-M restrictions. Repo verified 2026-12-13 |
| Ubisoft CHORD (`Ubisoft/ubisoft-laforge-chord`) | Single-texture PBR estimation (basecolor/normal/height/roughness/metalness) | ❌ Ubisoft Machine Learning License, research-only, gated checkpoint; texture input, not video - **not used** (verified 2026-12-13) |
| Apple Depth Pro / Depth Pro 2 (`apple/DepthPro`) | Sharp metric depth (+ focal) | ❌ Apple Machine Learning Research Model licence, non-commercial research only - **not used** (verified 2026-12-13) |
| Lotus-2 (depth+normal) | FLUX-based geometric dense prediction, SOTA affine depth in its paper | ⚠️ No official licence-verified weights repo found 2026-12-13 (only third-party uploads; FLUX [dev] base is non-commercial) - **not listed** until the authors publish weights + terms |
| MapAnything Apache variant (`facebook/map-anything-apache`) | Metric depth + camera pose/intrinsics from one or many views, in Models library (not wired - needs the mapanything package + a DA3 benchmark on a user clip) | Apache-2.0 ✅ verified 2026-12-14 (official facebookresearch/map-anything licence section + HF card agree). ⚠️ The default `facebook/map-anything` checkpoint upstream loads first is CC-BY-NC-4.0 - only the `-apache` repo may ever be wired |
| MoGe-3 ViT-G (`microsoft/moge-3-vitg`) | Largest MoGe-3 checkpoint (1.25B), in Models library (not wired) | ⚠️ Weights CC-BY-NC-SA-4.0 non-commercial, same as ViT-L; code MIT does not cover weights. Verified 2026-12-14 |
| Robust Video Matting (RVM) | Temporally coherent human video matting | ❌ Code GPL-3.0 (copyleft - linking would relicence AMVFX), human-only; weights licence not stated separately - **not used** (verified 2026-12-14). BiRefNet/BEN2 remain the alpha candidates |
| ZipDepth (`fabiotosi92/ZipDepth`, ECCV 2026) | 6.1M-param lightweight relative depth, ONNX-exportable, distilled from Depth Anything V2 Large | MIT code + weights in the GitHub repo (verified 2026-12-14) but no official HF repo (only third-party derivatives), and its own table trails DA-V2-Small on accuracy - a speed/size option for a future lite profile, not a quality upgrade; not listed until official packaging exists |
| DepthCrafter (`tencent/DepthCrafter`) | Temporally consistent video depth | ❌ Tencent licence, academic/research only (built on Stable Video Diffusion non-commercial terms) — **not used** (verified 2026-12-12); Video Depth Anything Small (Apache-2.0) remains the video-depth candidate |
| SAM 2.1 Hiera Large (`facebook/sam2.1-hiera-large`) | Promptable image/video segmentation with streaming-memory propagation — temporally consistent alpha candidate, in Models library (not wired: hard mask, needs a point/box prompt UI + trimap edge refinement + a user-clip benchmark) | Apache-2.0 ✅ checkpoints explicitly (official HF card + facebookresearch/sam2 licence section, verified 2026-12-15) — the permissive answer to MatAnyone (S-Lab non-commercial) and RVM (GPL-3.0) |
| ViTMatte Base (`hustvl/vitmatte-base-composition-1k`) | Trimap-based soft-alpha refinement (hair/semi-transparency edges a coarse BiRefNet/SAM 2 mask lacks), in Models library (not wired) | ⚠️ HF lists weights Apache-2.0, but Composition-1k is built from Adobe's Deep Image Matting dataset, whose terms restrict trained models to non-commercial use — catalogued with that caveat and classified non-commercial, never a commercial default (verified 2026-12-15) |
| MODNet (`Xenova/modnet` ONNX) | Real-time trimap-free portrait matting (~26 MB ONNX, CPU), lite-profile alpha option in Models library (not wired; portrait-only, degrades on general subjects) | Apache-2.0 ✅ official ZHKKKe/MODNet releases code, models and demos under Apache-2.0; Xenova repo is the ONNX export (verified 2026-12-15) |
| UniDepth V2 (`lpiccinelli/unidepth-v2-vitl14`) | Universal metric depth + camera intrinsics from one image | ❌ CC-BY-NC-4.0 (official repo licence section, verified 2026-12-15; third-party "MIT" claims describe wrappers, not the weights) — **not used**; DA3 Metric / MapAnything-Apache remain the metric candidates |
| Metric3D v2 (`JUGGHM/Metric3D`) | Metric depth + surface normals in one model | ⚠️ Code BSD-2-Clause but **no separate weights licence stated** and upstream asks commercial users to contact the authors — silence is not permission, so **not listed** until weights terms are explicit (verified 2026-12-15) |
| GeoWizard (depth+normal diffusion) | Joint consistent depth + normals from one image | ⚠️ No official licence-verified HF weights repo found 2026-12-15 (only third-party uploads; Stable Diffusion 2 base carries RAIL terms) — **not listed**, same rule as Lotus-2 |
| Marigold Depth v1.1 (`prs-eth/marigold-depth-v1-1`) | Diffusion affine-invariant depth | CreativeML Open RAIL++-M ⚠️ verified 2026-12-15 — real, but no evidence it beats the catalogued DA3/Lotus depth candidates, so not listed; depth slot is not the bottleneck |
| Material Anything estimator (`xanderhuang/material_estimator`, 3DTopia/MaterialAnything) | Albedo + roughness + metallic + bump per view — closest rival to the wired Marigold IID Appearance, in Models library (not wired: object/mesh-centric, each view also needs a normal map + illumination-confidence mask + text prompt, trained on rendered Objaverse objects; needs those inputs synthesised from AMVFX passes + a user-clip benchmark vs Marigold IID) | ⚠️ HF card tags weights Apache-2.0 and the official repo is Apache-2.0, but the backbone is Stable Diffusion 2.1 (CreativeML Open RAIL++-M) — catalogued as restricted, not permissive (verified 2026-12-16) |
| DualMat (MM '25) | Single-image PBR (albedo + metallic/roughness), SOTA claims vs Objaverse baselines | ⚠️ No permissively licensed weights release found 2026-12-16 (paper/project page only) — **not listed** until official weights + terms exist, same rule as Lotus-2/GeoWizard |
| IntrinsicAnything (zju3dv) | Albedo/specular diffusion priors for inverse rendering | ❌ Not a per-frame pass model: it regularises optimisation over posed multi-view captures under unknown lighting; the only HF upload found is a 30.9 GB third-party copy with no licence tag — **not used** (verified 2026-12-16) |
| Marigold IID Appearance ONNX export (`kurzemnieks/marigold-iid-appearance-onnx`) | fp16 ONNX graphs of the wired IID model — could one day give lite/CPU basecolor+roughness+metallic | ⚠️ CreativeML Open RAIL++-M (same as upstream), but a brand-new third-party export (uploaded 2026-12-15, 0 downloads) — a lead to verify against the incumbent's outputs, **not catalogued** until that check exists |

## Why two profiles?

- **lite** — ONNX models only, runs on a CPU (including free Hugging Face
  Spaces). Passes: source, alpha, depth, normal (derived), AO.
- **gpu** — adds the Marigold diffusion models for base color, roughness,
  metallic and model normals, plus the derived specular pass. This is the
  full 7-pass Beeble-equivalent set.


## FFmpeg (video encode only)

Image-sequence, EXR and still generation never need FFmpeg. For
video output AMVFX resolves, in order: `$AMVFX_FFMPEG`, PATH, the
static binary bundled by the `imageio-ffmpeg` wheel (in
requirements; auto-installed into the app venv on demand if
missing), then an app-local `tools/` folder. Licence honesty: the
imageio-ffmpeg Python wrapper is BSD-2-Clause; the static FFmpeg
binary it bundles is a separate work under LGPL/GPL depending on
build configuration (the Windows build enables GPL components such
as libx264). AMVFX invokes it as a subprocess only; redistributing
a frozen build that bundles the binary must satisfy that binary's
licence (notices/source offer) for the exact build shipped.
