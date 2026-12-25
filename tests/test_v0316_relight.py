"""v0.317.2 Relight: Blender-style light types + roles, per-light
gobos, taller Input-Output chain, fast drag preview.

Pins: sun directional/no-falloff, area softbox, spot cone,
roles (key picker), per-light gobo patterns incl window/grid,
legacy global gobo still on key, AE parallel->sun, fast preview
diffuse-only + latency at drag width, renderer add-light/type/
role/gobo wiring, chain height.
"""
import os
import time

import numpy as np

from amvfx import relight

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def settings(lights, **kw):
    return relight.RelightSettings.from_dict(
        {"lights": lights, **kw})


def test_light_types_and_roles_clean():
    s = settings([
        {"name": "sun1", "kind": "sun", "role": "key",
         "sun_angle": 12},
        {"name": "soft", "kind": "area", "role": "fill",
         "area_size": 3},
        {"name": "bad", "kind": "laser", "role": "boss"}])
    by_name = {l.name: l for l in s.lights}
    assert by_name["sun1"].kind == "sun"
    assert by_name["soft"].area_size == 3
    assert by_name["bad"].kind == "point"      # named fallback
    assert by_name["bad"].role == "custom"
    assert any("laser" in a for a in s.adjustments)
    assert relight.key_light_of(s).name == "sun1"
    assert relight.light_role(by_name["key"]) == "key"


def test_sun_is_directional_area_is_soft():
    src = np.full((40, 60, 3), 0.5, np.float32)
    sun = settings([{"name": "key", "kind": "sun", "role": "key",
                     "azimuth": 0, "elevation": 90,
                     "intensity": 1.5}],
                   ambient_intensity=0)
    out_sun = relight.relight_frame(src, {}, sun)
    # Flat normal facing camera, sun overhead: uniform-ish.
    assert out_sun.std() < 0.05
    near = settings([{"name": "key", "kind": "point",
                      "distance": 0.6, "intensity": 1.5}],
                    ambient_intensity=0)
    out_near = relight.relight_frame(src, {}, near)
    assert out_near.std() > out_sun.std()  # point falloff varies


def test_per_light_gobos_and_legacy_global():
    for pattern in ("blinds", "window", "caustics", "grid",
                    "foliage"):
        s = settings([{"name": "key", "gobo_pattern": pattern,
                       "gobo_strength": 0.9}])
        m = relight.gobo_pattern_map(s, s.lights[0], (40, 60))
        assert m is not None and m.max() > m.min(), pattern
    # Two lights, different gobos: each map follows its light.
    s = settings([
        {"name": "key", "gobo_pattern": "blinds",
         "gobo_strength": 0.9},
        {"name": "fill", "gobo_pattern": "window",
         "gobo_strength": 0.9}])
    a = relight.gobo_pattern_map(s, s.lights[0], (40, 60))
    b = relight.gobo_pattern_map(s, s.lights[1], (40, 60))
    assert not np.allclose(a, b)
    # Legacy settings-level gobo still resolves.
    legacy = settings([{"name": "key"}],
                      gobo_pattern="blinds", gobo_strength=0.8)
    assert relight.gobo_pattern_map(
        legacy, legacy.lights[0], (40, 60)) is not None
    src = np.full((40, 60, 3), 0.5, np.float32)
    out, comp = relight.relight_frame(src, {}, s,
                                      return_components=True)
    assert out.shape == src.shape


def test_ae_parallel_reads_as_sun():
    light, notes = relight.ae_light_to_amvfx(
        {"name": "Sun", "type": "parallel",
         "position": [960, 200, -500], "intensity": 100},
        1920, 1080)
    assert light["kind"] == "sun"
    assert any("sun" in n for n in notes)


def test_fast_preview_latency_and_honesty():
    rng = np.random.default_rng(1)
    h, w = 216, 384  # drag width the renderer requests
    src = rng.random((h, w, 3), dtype=np.float32)
    passes = {k: rng.random((h, w), dtype=np.float32)
              for k in ("depth", "alpha")}
    passes["normal"] = rng.random((h, w, 3), dtype=np.float32)
    s = settings([
        {"name": "key", "kind": "sun", "role": "key",
         "gobo_pattern": "blinds", "gobo_strength": 0.8,
         "intensity": 1.6},
        {"name": "fill", "kind": "area", "role": "fill",
         "intensity": 0.5},
        {"name": "rim", "kind": "point", "role": "rim",
         "intensity": 0.8}])
    out, comp = relight.relight_frame(
        src, passes, s, return_components=True, fast_preview=True)
    assert out.shape == src.shape
    assert comp["fast_preview"] is True
    assert any("fast drag preview" in d for d in comp["derived"])
    times = []
    for i in range(9):
        s.lights[0].azimuth = 300 + i * 5
        start = time.perf_counter()
        relight.relight_frame(src, passes, s, fast_preview=True)
        times.append((time.perf_counter() - start) * 1000)
    median = sorted(times)[len(times) // 2]
    print(f"fast drag preview median {median:.1f}ms at {w}x{h}")
    assert median < 100, median


def test_renderer_relight_wiring_and_chain_height():
    app = read("desktop", "renderer", "app.js")
    for pin in ("add-light", "delete-light", "light-kind",
                "light-role", "light-gobo", "Gobo (this light)",
                "fast_preview", "refreshRelightPreview(true)",
                "Type (Blender-style)"):
        assert pin in app, pin
    css = read("desktop", "renderer", "styles.css")
    assert "--chain-h:152px" in css
    assert "height:118px" in css
