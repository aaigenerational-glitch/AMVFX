# Pass-aware relight effects — audit (v0.251.0)

Audit finding that prompted this: `apply_post_chain(out, settings,
depth, alpha)` received only depth+alpha, and its caller
`relight_frame` discarded normal / NdotV / albedo / roughness /
metallic / F0 / AO / specular / diffuse / shadow_amount / rim it
had just computed. Only depth_blur, light_wrap and edge_glow
touched a pass, shallowly (luminance/alpha edges). The whole
chain also ran **before** the alpha composite, so every
background/lens effect (depth blur, blur, grain, vignette, CA,
god rays over the plate) was replaced by the raw plate when
`composite_alpha` was on.

## Chain order

```
shading (diffuse/specular/rim/fog/gobo/god-rays subject share/
         shadow tint/contrast)
  -> subject grade   (apply_post_chain stage="subject")
  -> lineart preserve
  -> alpha composite (+ god-rays background share, screen blend)
  -> boundary        (stage="boundary": light_wrap, edge_glow)
  -> lens            (stage="lens": depth_blur, blur, diffusion,
                      halation, glow, chromatic_aberration,
                      vignette, grain)
```

`apply_post_chain(stage="all")` (default, back-compatible single
call) runs subject -> boundary -> lens on one image with no
composite in between. Neutral settings return the input
untouched **per stage** (no clip), so an untouched look is
byte-identical and a grain-only look does not clip subject
highlights before the composite.

Components bundle (`components=` dict or same-named kwargs,
kwargs win): `depth, alpha, normal` (signed [-1,1]), `ndv,
albedo` (sRGB), `roughness, metallic, f0` (linear), `ao,
specular, diffuse, rim` (linear terms), `shadow_amount,
background` (plate), `key_colour, rim_colour`, and `used`
provenance (pass names actually supplied, so a derived flat
depth / constant roughness / derived AO is noted as a fallback
in `notes`/`derived`, not silently treated as a real pass).
Aliases: `basecolor->albedo`, `specular_light->specular`,
`diffuse_light->diffuse`, `used_passes->used`.

All blur radii scale by `min(H,W)/256` (`_scaled_radius`): a
radius is a look at a 256px short side, not a fixed pixel count
that vanishes at production resolution.

## Per-effect wiring

| Effect | Stage | Passes / terms used | Fallback (noted) |
|---|---|---|---|
| temperature, tint, saturation, vibrance, hue_shift, whites, blacks, lift, gain, gamma, teal_orange, sepia, bleach_bypass, cross_process, duotone | subject | — global grade by design | n/a |
| contrast | shading | — global grade by design | n/a |
| highlights | subject | specular/F0/metallic source mask | luminance mask |
| shadows_lift | subject | lifts cast `shadow_amount`, gated by AO (creases stay) | luminance mask |
| split toning | subject | shadow side by shadow_amount+AO, highlight side by specular | luminance masks |
| posterize | subject | bands on albedo luminance (chroma preserved), backed off at specular | diffuse, then image luminance |
| dehaze | subject | strength ∝ (1-depth) | uniform |
| clarity, sharpen | subject | suppressed at alpha/depth/normal discontinuities, boosted by normal variation; premultiplied blur | no suppression |
| outline | subject | alpha silhouette + depth + normal discontinuity, luminance edges retained | luminance only |
| light_wrap | boundary | background-only premultiplied sample, tinted by key colour, fresnel (NdotV) gated, inside alpha edge | skipped without alpha; ungated without ndv |
| edge_glow | boundary | rim/key colour, fresnel + F0 (+metallic) extended past silhouette | skipped without alpha; white/ungated |
| depth_blur | lens | multi-radius CoC by \|depth−focal\|, alpha-premultiplied depth-weighted layer blur | skipped without depth; uniform on derived flat depth (noted) |
| blur, diffusion | lens | alpha-premultiplied subject/background layers, depth-weighted | plain blur |
| halation, glow | lens | bright source weighted by specular/F0/metallic, radius by roughness (tight smooth → wide rough) | luminance source, fixed radius |
| chromatic_aberration | lens | radial, ∝ defocus \|depth−focal\| + depth edges | radial only |
| vignette | lens | `vignette_protect_subject` (0..1, default 0.75): alpha subject protected, gated by depth | full-frame |
| grain | lens | luminance-weighted, thickened by AO + cast shadow, per-frame seed | luminance only |
| fog | shading | exponential (Beer–Lambert) in depth, endpoints match old linear ramp | — (derived flat depth = uniform) |
| gobo | shading | depth parallax along light direction | flat 0.5 depth = old map |
| god rays | shading+composite | depth + alpha occlusion, gobo-modulated; background share survives composite | — |
| shadow tint | shading | cast/gobo shadow **and** AO occlusion | — |
| lineart preserve | subject | basecolor ink mask + near-black plate ink; baked shading above ink threshold no longer counts | source mask (old behaviour) |
| rim (shading) | shading | fresnel NdotV, alpha-gated (unchanged) | — |

Global colour tools stay global deliberately: they are a grade,
not a material/lens response, and pass-gating them would make
the same look render differently depending on which passes a
job happened to generate.

## Intentional behaviour changes

- Lens/boundary effects now apply to the composited frame, so
  background depth blur / grain / vignette / CA / glow / god
  rays are visible with `composite_alpha` on (previously
  discarded). Subject grade still grades only the subject.
- `glow_strength` moved from pre-post shading into the lens
  stage of `apply_post_chain` (specular-sourced, roughness
  radius); calling `apply_post_chain` with glow set now applies
  it. Neutral glow (0) is unchanged.
- Spatial radii are resolution-scaled (identical at 256px short
  side, smaller below, larger above).
- CA is radial/defocus-scaled instead of a uniform horizontal
  shift; posterize bands luminance/albedo instead of per-channel
  quantising; grain is luminance/AO/shadow weighted; fog is
  exponential in depth; vignette protects the subject by
  default (`vignette_protect_subject=0` restores the classic
  full-frame vignette).
- Missing/derived-pass fallbacks are reported in
  `notes`/`derived` per effect instead of silently degrading.
