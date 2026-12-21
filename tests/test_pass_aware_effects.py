"""Pass-aware post chain (v0.251.0): every wired effect must
actually depend on its pass -- same image, different
depth/normal/alpha/specular/... -> different result -- while
neutral settings stay byte-identical and missing/derived passes
fall back with a note. Audit table: docs/PASS_AWARE_EFFECTS.md.
"""
import numpy as np
import pytest

from amvfx import relight

H = W = 96


def settings(**kw):
    return relight.RelightSettings.from_dict(kw)


def gradient():
    x = np.linspace(0.05, 0.95, W, dtype=np.float32)
    img = np.repeat(np.repeat(x[None, :], H, axis=0)[..., None],
                    3, axis=2)
    return img.copy()


def checker(cell=4, lo=0.15, hi=0.85):
    yy, xx = np.mgrid[0:H, 0:W]
    board = ((xx // cell + yy // cell) % 2).astype(np.float32)
    img = lo + (hi - lo) * board
    return np.repeat(img[..., None], 3, axis=2).copy()


def uniform(value=0.5):
    return np.full((H, W, 3), value, np.float32)


def const(value):
    return np.full((H, W), value, np.float32)


def step(left, right):
    out = np.full((H, W), left, np.float32)
    out[:, W // 2:] = right
    return out


def differs(a, b):
    return not np.allclose(a, b, atol=1e-4)


# ---- neutrality / bundle plumbing --------------------------------

def test_neutral_byte_identical_every_stage():
    img = np.full((16, 16, 3), 1.8, np.float32)  # >1 highlights
    comps = {"depth": np.zeros((16, 16), np.float32),
             "alpha": np.zeros((16, 16), np.float32),
             "specular": np.ones((16, 16, 3), np.float32)}
    for stage in ("all", "subject", "boundary", "lens"):
        out = relight.apply_post_chain(
            img, settings(), components=comps, stage=stage)
        assert np.array_equal(out, img), stage
    # A lens-only look must not clip in the subject stage.
    out = relight.apply_post_chain(
        img, settings(grain_amount=0.5), stage="subject")
    assert np.array_equal(out, img)


def test_components_bundle_kwargs_and_validation():
    img = checker()
    comps = {"depth": const(0.0), "used": ["source", "depth"]}
    via_dict = relight.apply_post_chain(
        img, settings(depth_blur=0.8), components=comps)
    via_kwarg = relight.apply_post_chain(
        img, settings(depth_blur=0.8), depth=const(0.0),
        used=["source", "depth"])
    assert np.array_equal(via_dict, via_kwarg)
    # Explicit kwarg wins over the dict.
    override = relight.apply_post_chain(
        img, settings(depth_blur=0.8), components=comps,
        depth=const(0.7))
    assert differs(via_dict, override)
    notes = []
    relight.apply_post_chain(img, settings(depth_blur=0.8),
                             components=dict(comps, specualr=1),
                             notes=notes)
    assert any("specualr" in n for n in notes)
    with pytest.raises(ValueError):
        relight.apply_post_chain(
            img, settings(depth_blur=0.8),
            components={"depth": np.zeros((4, 4), np.float32)})
    with pytest.raises(ValueError):
        relight.apply_post_chain(img, settings(), stage="middle")


def test_global_colour_stays_global():
    img = gradient()
    a = relight.apply_post_chain(
        img, settings(temperature=0.6, saturation=1.6),
        components={"depth": const(0.0),
                    "specular": np.zeros((H, W, 3), np.float32)})
    b = relight.apply_post_chain(
        img, settings(temperature=0.6, saturation=1.6),
        components={"depth": const(1.0),
                    "specular": np.ones((H, W, 3), np.float32)})
    assert np.array_equal(a, b)


def test_missing_and_derived_pass_notes():
    img = checker()
    notes = []
    out = relight.apply_post_chain(
        img, settings(depth_blur=0.8, light_wrap=0.5,
                      edge_glow=0.5), notes=notes)
    joined = " ".join(notes)
    assert "depth_blur" in joined and "light_wrap" in joined
    assert "edge_glow" in joined
    assert np.allclose(out, img)  # all three skipped, not faked
    # Derived flat depth is noted as derived, via provenance.
    notes = []
    relight.apply_post_chain(
        img, settings(depth_blur=0.8),
        components={"depth": const(0.5), "used": ["source"]},
        notes=notes)
    assert any("depth_blur" in n and "derived" in n for n in notes)
    # Dehaze without depth still applies, uniformly, with a note.
    notes = []
    out = relight.apply_post_chain(
        img, settings(dehaze=0.8), notes=notes)
    assert differs(out, img)
    assert any("dehaze" in n for n in notes)


def test_resolution_scaled_radii():
    assert relight._scaled_radius(6, (256, 256)) == 6
    assert relight._scaled_radius(6, (1024, 512)) == 12
    assert relight._scaled_radius(6, (64, 64)) == 2
    assert relight._scaled_radius(1, (32, 32)) == 1


# ---- subject stage ------------------------------------------------

def test_highlights_follow_specular():
    img = uniform(0.9)
    lo = relight.apply_post_chain(
        img, settings(highlights=0.8),
        specular=np.zeros((H, W, 3), np.float32))
    hi = relight.apply_post_chain(
        img, settings(highlights=0.8),
        specular=np.ones((H, W, 3), np.float32))
    assert differs(lo, hi) and hi.mean() > lo.mean()


def test_shadows_lift_cast_shadow_not_ao():
    img = uniform(0.15)
    cast = relight.apply_post_chain(
        img, settings(shadows_lift=0.9),
        shadow_amount=const(1.0), ao=const(1.0))
    no_cast = relight.apply_post_chain(
        img, settings(shadows_lift=0.9),
        shadow_amount=const(0.0), ao=const(1.0))
    crease = relight.apply_post_chain(
        img, settings(shadows_lift=0.9),
        shadow_amount=const(1.0), ao=const(0.0))
    assert cast.mean() > no_cast.mean()
    assert crease.mean() < cast.mean()  # AO crease not lifted


def test_split_toning_pass_masks():
    img = uniform(0.3)
    base = relight.apply_post_chain(
        img, settings(split_shadow_strength=0.9,
                      split_highlight_strength=0.9),
        shadow_amount=const(0.0), ao=const(1.0),
        specular=np.zeros((H, W, 3), np.float32))
    shadowed = relight.apply_post_chain(
        img, settings(split_shadow_strength=0.9,
                      split_highlight_strength=0.9),
        shadow_amount=const(1.0), ao=const(1.0),
        specular=np.zeros((H, W, 3), np.float32))
    occluded = relight.apply_post_chain(
        img, settings(split_shadow_strength=0.9,
                      split_highlight_strength=0.9),
        shadow_amount=const(0.0), ao=const(0.0),
        specular=np.zeros((H, W, 3), np.float32))
    glossy = relight.apply_post_chain(
        img, settings(split_shadow_strength=0.9,
                      split_highlight_strength=0.9),
        shadow_amount=const(0.0), ao=const(1.0),
        specular=np.ones((H, W, 3), np.float32))
    assert differs(base, shadowed) and differs(base, occluded)
    assert differs(base, glossy)


def test_posterize_albedo_bands_preserve_specular():
    img = gradient()
    flat_albedo = relight.apply_post_chain(
        img, settings(posterize_mix=1.0), albedo=uniform(0.5))
    grad_albedo = relight.apply_post_chain(
        img, settings(posterize_mix=1.0), albedo=gradient())
    assert differs(flat_albedo, grad_albedo)
    glossy = relight.apply_post_chain(
        img, settings(posterize_mix=1.0), albedo=gradient(),
        specular=np.ones((H, W, 3), np.float32))
    assert differs(grad_albedo, glossy)
    # Specular backing-off keeps glossy closer to the original.
    assert np.abs(glossy - img).mean() \
        < np.abs(grad_albedo - img).mean()


def test_dehaze_by_depth():
    img = uniform(0.7)  # 0.5 is the dehaze formula's fixed point
    near = relight.apply_post_chain(
        img, settings(dehaze=0.9), depth=const(1.0))
    far = relight.apply_post_chain(
        img, settings(dehaze=0.9), depth=const(0.0))
    assert differs(near, far)


def test_clarity_sharpen_discontinuity_and_normals():
    img = checker()
    flat = relight.apply_post_chain(
        img, settings(clarity=0.9), depth=const(0.5),
        alpha=const(1.0))
    stepped = relight.apply_post_chain(
        img, settings(clarity=0.9), depth=step(0.1, 0.9),
        alpha=step(0.0, 1.0))
    assert differs(flat, stepped)
    flat_n = np.zeros((H, W, 3), np.float32)
    flat_n[..., 2] = 1.0
    varied_n = flat_n.copy()
    varied_n[::2, ::2] = [0.7, 0.0, 0.7]
    a = relight.apply_post_chain(
        img, settings(sharpen=1.0), normal=flat_n)
    b = relight.apply_post_chain(
        img, settings(sharpen=1.0), normal=varied_n)
    assert differs(a, b)


def test_outline_geometry():
    img = uniform(0.5)  # no luminance edges at all
    plain = relight.apply_post_chain(
        img, settings(outline_strength=1.0), depth=const(0.5),
        alpha=const(1.0))
    assert np.allclose(plain, img)
    by_depth = relight.apply_post_chain(
        img, settings(outline_strength=1.0), depth=step(0.2, 0.8))
    by_alpha = relight.apply_post_chain(
        img, settings(outline_strength=1.0), alpha=step(0.0, 1.0))
    normal = np.zeros((H, W, 3), np.float32)
    normal[..., 2] = 1.0
    normal[:, W // 2:] = [0.8, 0.0, 0.6]
    by_normal = relight.apply_post_chain(
        img, settings(outline_strength=1.0), normal=normal)
    for out in (by_depth, by_alpha, by_normal):
        assert differs(out, img)
        assert out[:, W // 2 - 1].mean() < 0.5  # line at the step


# ---- boundary stage -----------------------------------------------

def test_light_wrap_background_fresnel_key_tint():
    img = uniform(0.5)
    alpha = step(1.0, 0.0)
    red_bg = np.zeros((H, W, 3), np.float32)
    red_bg[..., 0] = 1.0
    blue_bg = np.zeros((H, W, 3), np.float32)
    blue_bg[..., 2] = 1.0
    wrap_red = relight.apply_post_chain(
        img, settings(light_wrap=1.0), alpha=alpha,
        background=red_bg, ndv=const(0.0))
    wrap_blue = relight.apply_post_chain(
        img, settings(light_wrap=1.0), alpha=alpha,
        background=blue_bg, ndv=const(0.0))
    assert differs(wrap_red, wrap_blue)
    # Background colour wraps inside the subject edge.
    edge_px = wrap_red[H // 2, W // 2 - 2]
    assert edge_px[0] > edge_px[2]
    facing = relight.apply_post_chain(
        img, settings(light_wrap=1.0), alpha=alpha,
        background=red_bg, ndv=const(1.0))
    assert differs(wrap_red, facing)  # fresnel gate
    tinted = relight.apply_post_chain(
        img, settings(light_wrap=1.0), alpha=alpha,
        background=uniform(0.8), ndv=const(0.0),
        key_colour="#ff0000")
    untinted = relight.apply_post_chain(
        img, settings(light_wrap=1.0), alpha=alpha,
        background=uniform(0.8), ndv=const(0.0))
    assert differs(tinted, untinted)


def test_edge_glow_fresnel_f0_colour():
    img = uniform(0.1)
    alpha = step(1.0, 0.0)
    base = relight.apply_post_chain(
        img, settings(edge_glow=1.0), alpha=alpha, ndv=const(1.0),
        f0=np.zeros((H, W, 3), np.float32))
    grazing = relight.apply_post_chain(
        img, settings(edge_glow=1.0), alpha=alpha, ndv=const(0.0),
        f0=np.zeros((H, W, 3), np.float32))
    metal_f0 = relight.apply_post_chain(
        img, settings(edge_glow=1.0), alpha=alpha, ndv=const(1.0),
        f0=np.ones((H, W, 3), np.float32))
    red_rim = relight.apply_post_chain(
        img, settings(edge_glow=1.0), alpha=alpha, ndv=const(0.0),
        f0=np.ones((H, W, 3), np.float32), rim_colour="#ff0000")
    assert differs(base, grazing) and grazing.mean() > base.mean()
    assert differs(base, metal_f0) and metal_f0.mean() > base.mean()
    glow_px = red_rim[H // 2, W // 2]  # first bg column
    assert glow_px[0] > glow_px[2]  # tinted, not white


# ---- lens stage -----------------------------------------------------

def test_depth_blur_coc_and_focal_identity():
    img = checker()
    focal = relight.apply_post_chain(
        img, settings(depth_blur=1.0, focal_depth=0.7),
        depth=const(0.7))
    assert np.allclose(focal, img)  # in focus: untouched
    far = relight.apply_post_chain(
        img, settings(depth_blur=1.0, focal_depth=0.7),
        depth=const(0.0))
    mid = relight.apply_post_chain(
        img, settings(depth_blur=1.0, focal_depth=0.7),
        depth=const(0.35))
    assert differs(far, img) and differs(far, mid)
    # More defocus = more blur (less checker contrast).
    assert far.std() < mid.std() < img.std()


def test_blur_diffusion_alpha_premultiplied_depth_weighted():
    # Textured subject over a flat plate: premultiplied layers
    # keep plate colour out of the subject edge (two flat colours
    # would make layered and plain blur identical).
    img = checker()
    img[:, W // 2:] = [0.0, 0.0, 1.0]
    plain = relight.apply_post_chain(img, settings(blur_amount=1.0))
    premult = relight.apply_post_chain(
        img, settings(blur_amount=1.0), alpha=step(1.0, 0.0))
    assert differs(plain, premult)
    edge = slice(W // 2 - 3, W // 2)
    assert premult[:, edge, 2].mean() < plain[:, edge, 2].mean()
    board = checker()
    flat_depth = relight.apply_post_chain(
        board, settings(diffusion=1.0), depth=const(0.5))
    grad_depth = relight.apply_post_chain(
        board, settings(diffusion=1.0),
        depth=np.repeat(np.linspace(0, 1, W, dtype=np.float32)[None],
                        H, axis=0))
    assert differs(flat_depth, grad_depth)


def _bright_spot():
    img = uniform(0.05)
    img[H // 2 - 4:H // 2 + 4, W // 2 - 4:W // 2 + 4] = 1.0
    return img


@pytest.mark.parametrize("effect", ["halation", "glow_strength"])
def test_halation_glow_specular_roughness_metallic(effect):
    img = _bright_spot()
    kw = {effect: 1.0}
    no_spec = relight.apply_post_chain(
        img, settings(**kw),
        specular=np.zeros((H, W, 3), np.float32),
        roughness=const(0.5))
    spec = relight.apply_post_chain(
        img, settings(**kw),
        specular=np.ones((H, W, 3), np.float32),
        roughness=const(0.5))
    assert differs(no_spec, spec)
    smooth = relight.apply_post_chain(
        img, settings(**kw),
        specular=np.ones((H, W, 3), np.float32),
        roughness=const(0.0))
    rough = relight.apply_post_chain(
        img, settings(**kw),
        specular=np.ones((H, W, 3), np.float32),
        roughness=const(1.0))
    assert differs(smooth, rough)  # halo radius follows roughness
    metal = relight.apply_post_chain(
        img, settings(**kw), metallic=const(1.0),
        roughness=const(0.5))
    dielectric = relight.apply_post_chain(
        img, settings(**kw), metallic=const(0.0),
        roughness=const(0.5))
    assert differs(metal, dielectric)


def test_chromatic_aberration_defocus_radial():
    img = checker(cell=2)
    focal = relight.apply_post_chain(
        img, settings(chromatic_aberration=1.0, focal_depth=0.7),
        depth=const(0.7))
    far = relight.apply_post_chain(
        img, settings(chromatic_aberration=1.0, focal_depth=0.7),
        depth=const(0.0))
    assert differs(focal, far)
    assert differs(far, img)
    # Centre stays cleaner than corners (radial).
    centre = np.abs(far[H // 2 - 4:H // 2 + 4,
                         W // 2 - 4:W // 2 + 4]
                    - img[H // 2 - 4:H // 2 + 4,
                          W // 2 - 4:W // 2 + 4]).mean()
    corner = np.abs(far[:12, :12] - img[:12, :12]).mean()
    assert corner > centre


def test_vignette_protects_subject():
    img = uniform(0.8)
    protected = relight.apply_post_chain(
        img, settings(vignette_strength=1.0),
        alpha=const(1.0), depth=const(1.0))
    unprotected = relight.apply_post_chain(
        img, settings(vignette_strength=1.0),
        alpha=const(0.0), depth=const(1.0))
    assert protected[0, 0].mean() > unprotected[0, 0].mean()
    # The option off restores the classic full-frame vignette.
    classic = relight.apply_post_chain(
        img, settings(vignette_strength=1.0,
                      vignette_protect_subject=0.0),
        alpha=const(1.0), depth=const(1.0))
    assert np.allclose(classic, unprotected)
    # Far subject (low depth) is not protected like a near one.
    far_subject = relight.apply_post_chain(
        img, settings(vignette_strength=1.0),
        alpha=const(1.0), depth=const(0.0))
    assert far_subject[0, 0].mean() < protected[0, 0].mean()
    s = settings(vignette_protect_subject=5)
    assert s.vignette_protect_subject == 1 and s.adjustments


def test_grain_luminance_ao_shadow():
    img = uniform(0.5)
    clean = relight.apply_post_chain(
        img, settings(grain_amount=0.8), ao=const(1.0),
        shadow_amount=const(0.0))
    occluded = relight.apply_post_chain(
        img, settings(grain_amount=0.8), ao=const(0.0),
        shadow_amount=const(0.0))
    shadowed = relight.apply_post_chain(
        img, settings(grain_amount=0.8), ao=const(1.0),
        shadow_amount=const(1.0))
    assert differs(clean, occluded) and differs(clean, shadowed)
    assert np.abs(occluded - img).mean() > np.abs(clean - img).mean()
    dark = relight.apply_post_chain(
        uniform(0.1), settings(grain_amount=0.8), ao=const(1.0))
    bright = relight.apply_post_chain(
        uniform(0.95), settings(grain_amount=0.8), ao=const(1.0))
    assert np.abs(dark - 0.1).mean() > np.abs(bright - 0.95).mean()


# ---- shading-stage pass wiring --------------------------------------

def test_gobo_depth_parallax():
    s = settings(gobo_pattern="blinds", gobo_strength=0.8)
    light = s.light("key")
    flat = relight.gobo_pattern_map(s, light, (H, W))
    mid = relight.gobo_pattern_map(
        s, light, (H, W), depth=const(0.5))
    near = relight.gobo_pattern_map(
        s, light, (H, W), depth=const(1.0))
    far = relight.gobo_pattern_map(
        s, light, (H, W), depth=const(0.0))
    assert np.allclose(flat, mid)
    assert differs(near, far)


def test_god_rays_alpha_occlusion():
    s = settings(god_rays_strength=1.0)
    light = s.light("key")
    open_rays = relight.god_rays_map(
        s, light, const(0.2), alpha=const(0.0))
    occluded = relight.god_rays_map(
        s, light, const(0.2), alpha=const(1.0))
    assert occluded.max() < open_rays.max() * 0.3


def _ambient_only(**kw):
    lights = [{"name": name, "enabled": False}
              for name in ("key", "fill", "rim", "back")]
    base = {"lights": lights, "ambient_color": "#ffffff",
            "ambient_intensity": 1.0, "rim_strength": 0.0,
            "lineart_preserve": 0.0, "composite_alpha": False}
    base.update(kw)
    return base


def test_fog_exponential_in_depth():
    src = uniform(0.5)
    outs = {}
    for label, depth in (("near", 1.0), ("mid", 0.5), ("far", 0.0)):
        outs[label] = relight.relight_frame(
            src, {"depth": const(depth), "basecolor": src,
                  "ao": const(1.0)},
            _ambient_only(fog_strength=1.0, fog_color="#000000"))
    # Exponential: mid-depth is much more than half-fogged.
    near, mid, far = (outs[k].mean() for k in ("near", "mid", "far"))
    assert far < mid < near
    assert (near - mid) > (mid - far)


def test_shadow_tint_includes_ao():
    src = uniform(0.6)
    kw = _ambient_only(shadow_tint="#0000ff",
                       shadow_tint_strength=0.9, shadow_strength=0.0)
    open_ao = relight.relight_frame(
        src, {"basecolor": src, "ao": const(1.0),
              "depth": const(0.5)}, kw)
    crease = relight.relight_frame(
        src, {"basecolor": src, "ao": const(0.0),
              "depth": const(0.5)}, kw)
    assert differs(open_ao, crease)
    # Crease picks up the blue tint even with no cast shadow.
    assert crease[..., 2].mean() > crease[..., 0].mean()


def test_lineart_basecolor_mask():
    # Baked shading: source mid-dark, albedo bright -> not ink.
    src = uniform(0.25)
    bright_albedo = relight.relight_frame(
        src, {"basecolor": uniform(0.9), "depth": const(0.5),
              "ao": const(1.0)}, _ambient_only(lineart_preserve=1.0))
    dark_albedo = relight.relight_frame(
        src, {"basecolor": uniform(0.05), "depth": const(0.5),
              "ao": const(1.0)}, _ambient_only(lineart_preserve=1.0))
    assert dark_albedo.mean() < bright_albedo.mean()
    # Near-black plate ink survives even if basecolor cleaned it.
    ink_src = uniform(0.02)
    ink = relight.relight_frame(
        ink_src, {"basecolor": uniform(0.9), "depth": const(0.5),
                  "ao": const(1.0)},
        _ambient_only(lineart_preserve=1.0))
    assert ink.mean() < bright_albedo.mean() * 0.6


# ---- caller: bundle + split order -----------------------------------

def test_relight_frame_passes_full_bundle_in_stage_order(monkeypatch):
    calls = []
    original = relight.apply_post_chain

    def spy(out, settings_, **kw):
        calls.append((kw.get("stage"), dict(kw.get("components")
                                            or {})))
        return original(out, settings_, **kw)

    monkeypatch.setattr(relight, "apply_post_chain", spy)
    src = uniform(0.5)
    passes = {"alpha": step(1.0, 0.0), "depth": const(0.6),
              "basecolor": src, "ao": const(0.9)}
    relight.relight_frame(src, passes, {"grain_amount": 0.5})
    assert [stage for stage, _ in calls] == \
        ["subject", "boundary", "lens"]
    for _stage, comps in calls:
        for key in ("depth", "alpha", "normal", "ndv", "albedo",
                    "roughness", "metallic", "f0", "ao", "specular",
                    "diffuse", "shadow_amount", "background",
                    "used"):
            assert key in comps, key
        assert "depth" in comps["used"]


def test_lens_and_rays_survive_alpha_composite():
    src = checker()
    passes = {"alpha": step(1.0, 0.0), "depth": const(0.1),
              "basecolor": src, "ao": const(1.0)}
    # Vignette darkens the background corner despite alpha=0
    # there (old order: composite restored the raw plate).
    out = relight.relight_frame(
        src, passes, {"vignette_strength": 1.0,
                      "vignette_protect_subject": 0.0,
                      "lineart_preserve": 0.0})
    assert out[0, -1].mean() < src[0, -1].mean()
    # Grain reaches the background.
    out = relight.relight_frame(
        src, passes, {"grain_amount": 0.9, "lineart_preserve": 0.0})
    assert differs(out[:, W // 2:], src[:, W // 2:])
    # God rays shaft over the background plate.
    dark = uniform(0.05)
    rays = relight.relight_frame(
        dark, {"alpha": step(1.0, 0.0), "depth": const(0.1),
               "basecolor": dark, "ao": const(1.0)},
        {"god_rays_strength": 1.5, "lineart_preserve": 0.0})
    assert rays[:, W // 2:].mean() > dark[:, W // 2:].mean() + 0.01
