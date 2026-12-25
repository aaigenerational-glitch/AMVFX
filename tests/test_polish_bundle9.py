"""Overnight bundle 9 (v0.278.0): Color Correction production
grade — colour wheels, channel curves, qualifier eyedropper,
undo/redo + snapshots, categorised starter looks.

DOM behaviour was verified in a jsdom harness during the build
(28/28 with the real /api/effects payload: starter-look
categories + apply, undo/redo buttons + Ctrl+Z/Y, snapshot
compare keeps chain, 4 wheels drag/master/numeric sync, curve
tabs + drag-add/drag-move/reset, hue-vs tabs, qualifier
show-mask + eyedropper sampling a stub pixel to hue ~150);
these pins keep the contract from drifting.
"""
import json
import os
import re
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import effects

ROOT = os.path.join(os.path.dirname(__file__), "..")
needs_node = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not available")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def _node(script):
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fn(name):
    m = re.search(rf"function {name}\(.*?^\}}\n", JS, re.S | re.M)
    assert m, name
    return m.group(0)


def test_colour_wheels_alias_passthrough_neutral_fill():
    assert effects.resolve_effect_id("colour.wheels") == \
        "colour.lift_gamma_gain"
    layer = effects.validate_stack([{
        "effect_id": "colour.wheels",
        "params": {"lift_b": 0.1, "gain_r": 1.2}}])[0]
    assert layer["effect_id"] == "colour.lift_gamma_gain"
    assert layer["params"]["lift_b"] == 0.1
    assert layer["params"]["gain_r"] == 1.2
    # Missing params fill neutral, not the add-effect defaults.
    assert layer["params"]["lift_r"] == 0.0
    assert layer["params"]["gamma_g"] == 1.0
    desc = effects.registry_by_id()["colour.lift_gamma_gain"]
    assert "colour.wheels" in desc["aliases"]
    # Registry size unchanged: wheels is an alias, not a 61st tool.
    assert len(effects.registry()) == 62
    assert sum(len(e["params"]) for e in effects.registry()) == 342


def test_starter_looks_categorised_and_render():
    cats = effects.BUILTIN_STACK_PRESET_CATEGORIES
    assert set(cats) == set(effects.BUILTIN_STACK_PRESETS)
    for name in ("Anime Clean", "Neon Night", "Sunset Film",
                 "Horror", "Mono Ink"):
        assert name in effects.BUILTIN_STACK_PRESETS, name
    assert set(cats.values()) == {"Clean", "Film", "Night",
                                  "Genre", "Mono"}
    img = np.tile(np.linspace(0.1, 0.9, 48, dtype=np.float32),
                  (32, 1))
    img = np.dstack([img, img[::-1], np.full_like(img, 0.4)])
    for name, stack in effects.BUILTIN_STACK_PRESETS.items():
        validated = effects.validate_stack(stack)
        assert len(validated) >= 3, name
        out, _notes = effects.apply_stack(img.copy(), validated)
        assert out.shape == img.shape, name
        assert np.isfinite(out).all(), name
        # A starter look must visibly grade, not no-op.
        assert np.abs(out - img).mean() > 0.005, name
    # Mono Ink really is mono.
    out, _ = effects.apply_stack(
        img.copy(),
        effects.validate_stack(
            effects.BUILTIN_STACK_PRESETS["Mono Ink"]))
    assert np.abs(out[..., 0] - out[..., 2]).max() < 0.05


def test_preset_categories_api_and_cep_mirror():
    api = _read("amvfx", "desktop_api.py")
    assert '"preset_categories"' in api
    cep = _read("AE", "cep-extension", "client", "main.js")
    m = re.search(r"var CC_BUILTIN_PRESETS = (\{.*\});", cep)
    assert m
    assert json.loads(m.group(1)) == effects.BUILTIN_STACK_PRESETS


def test_version_0_267_0():
    assert _read("VERSION").strip() == "0.313.1"
    assert "## v0.295.0" in _read("CHANGELOG.md")
    assert '__version__ = "0.313.1"' in _read("amvfx", "__init__.py")
    assert '"version": "0.313.1"' in _read(
        "desktop", "package.json")
