import numpy as np
from amvfx import relight
POST = ["saturation","vibrance","temperature","tint","highlights",
"shadows_lift","whites","blacks","gamma","lift","gain","hue_shift",
"split_shadow_strength","split_highlight_strength",
"vignette_strength","vignette_size","grain_amount","sharpen",
"blur_amount","chromatic_aberration","halation","diffusion",
"depth_blur","focal_depth","light_wrap","edge_glow",
"outline_strength","posterize_mix","duotone_strength","sepia",
"bleach_bypass","clarity","dehaze","teal_orange","cross_process"]
def test_post_fields_exist_and_clean():
    assert len(POST) == 35
    for name in POST:
        assert name in relight.RelightSettings.__dataclass_fields__
    s = relight.RelightSettings.from_dict({"saturation": 99})
    assert s.saturation == 3 and s.adjustments
def test_post_chain_changes_and_neutral():
    rng = np.random.default_rng(2)
    src = rng.random((24, 32, 3), dtype=np.float32)
    passes = {"depth": rng.random((24, 32), dtype=np.float32),
              "alpha": rng.random((24, 32), dtype=np.float32)}
    base = relight.relight_frame(src, passes, {})
    assert np.allclose(base, relight.relight_frame(src, passes, {}))
    for name in POST:
        if name in ("vignette_size", "focal_depth"):
            continue  # modifiers, need their strength on
        val = {"saturation": 2, "gamma": 1.8, "gain": 1.5,
               "hue_shift": 90}.get(name, 0.8)
        out = relight.relight_frame(src, passes, {name: val})
        assert not np.allclose(base, out), name
def test_extra_tools_ui_registry():
    js = open("desktop/renderer/app.js").read()
    assert "RELIGHT_EXTRA_TOOLS" in js
    assert js.count('"key":') >= 63
