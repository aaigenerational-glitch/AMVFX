"""Anchor bundle 2026-12-17: import/update/stage/relight truth.

Defects pinned here, each reproduced before the fix:

- import_user_data reset every preference to defaults when the
  file had no "settings" section (presets-only backup) or was
  the wrong file entirely (a single-preset export picked in the
  settings-import dialog).
- A UTF-16 settings.json (Windows Notepad "Unicode" save) loaded
  as corrupt defaults, yet no settings.json.bak was made before
  the next save destroyed it -- the text-mode loader and the
  bytes-mode backup check disagreed on what "corrupt" means.
- A user extension manifest with a non-string id crashed
  list_extensions (unhashable) and 500'd the Extensions tab.
- apply_update accepted a partial archive (VERSION + amvfx/
  only) and DELETED every other payload item from the install,
  reporting success.
- Character Stage resized straight RGB and alpha separately, so
  the RGB under transparent pixels bled into edge pixels (dark
  fringe); depth re-placement must stay straight.
- Specular F0: derived in relight (raw sRGB albedo as linear)
  vs supplied as a pass (linearized on read) rendered the same
  job differently; dielectric F0 stored raw linearized to
  0.003, ~13x too weak.
- A non-executable ffmpeg (exec bit lost unzipping) was accepted
  by find_ffmpeg and crashed encode with raw PermissionError.
"""
import json
import os
import stat
import sys
import zipfile

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from amvfx import (character_stage, ffmpeg_tools, geometry,  # noqa: E402
                   io_utils, relight, updater)
from amvfx import settings as user_settings  # noqa: E402


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    return tmp_path


# ---------------------------------------------------------- import guard

def test_import_presets_only_keeps_preferences(user_dir):
    user_settings.save_settings({"theme": "sakura",
                                 "auto_update": False})
    result = user_settings.import_user_data(
        {"amvfx_export": 1,
         "custom_presets": {"Mine": {"cel_steps": 3}}})
    assert result["settings"]["theme"] == "sakura"
    assert result["settings"]["auto_update"] is False
    assert user_settings.load_settings()["theme"] == "sakura"
    assert "Mine" in user_settings.load_custom_presets()


def test_import_wrong_file_refused_untouched(user_dir):
    user_settings.save_settings({"theme": "sakura"})
    preset_file = {"amvfx_preset": 1, "name": "Mine",
                   "settings": {"cel_steps": 3}}
    look_file = {"amvfx_look": 1, "look": {"name": "Mine"}}
    for bad in (preset_file, look_file, {"hello": "world"}, {},
                {"settings": "not-an-object"}):
        with pytest.raises(ValueError):
            user_settings.import_user_data(bad)
        assert user_settings.load_settings()["theme"] == "sakura", bad


def test_import_full_export_still_replaces(user_dir):
    user_settings.save_settings({"theme": "sakura"})
    exported = user_settings.export_user_data()
    user_settings.save_settings({"theme": "mono"})
    result = user_settings.import_user_data(exported)
    assert result["settings"]["theme"] == "sakura"


# ------------------------------------------------------- UTF-16 settings

def test_utf16_settings_load_and_survive_save(user_dir):
    path = user_dir / "settings.json"
    path.write_bytes(json.dumps(
        {"theme": "sakura", "density": "compact"}).encode("utf-16"))
    settings, warnings = user_settings.load_settings_with_warnings()
    assert settings["theme"] == "sakura", warnings
    assert settings["density"] == "compact"
    assert warnings == []
    user_settings.save_settings({"theme": "neon"})
    assert user_settings.load_settings()["theme"] == "neon"


def test_utf16_presets_and_looks_load(user_dir):
    (user_dir / "custom_presets.json").write_bytes(json.dumps(
        {"amvfx_presets_schema": 2,
         "presets": {"Mine": {"cel_steps": 3}}}).encode("utf-16"))
    assert "Mine" in user_settings.load_custom_presets()


def test_corrupt_settings_still_backed_up(user_dir):
    path = user_dir / "settings.json"
    path.write_bytes(b"{not json at all")
    settings, warnings = user_settings.load_settings_with_warnings()
    assert warnings and "backed" in warnings[0]
    user_settings.save_settings({"theme": "neon"})
    assert (user_dir / "settings.json.bak").read_bytes() == \
        b"{not json at all"


# ---------------------------------------------------- extension manifest

def test_bad_extension_manifest_skipped_not_crash(user_dir):
    ext = user_dir / "extensions"
    ext.mkdir()
    (ext / "bad.json").write_text(json.dumps({"id": ["x"]}))
    (ext / "num.json").write_text(json.dumps({"id": 42}))
    (ext / "ok.json").write_text(json.dumps(
        {"id": "mine", "name": ["not", "text"], "version": 3}))
    out = user_settings.list_extensions()
    mine = [e for e in out if e["id"] == "mine"]
    assert len(mine) == 1
    assert mine[0]["name"] == "mine"       # coerced fallback
    assert mine[0]["version"] == "0.1"
    assert mine[0]["enabled"] is True


# ------------------------------------------------------------- updater

def _core_zip(path, version="9.9.9", skip=()):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AMVFX-main/VERSION", version + "\n")
        for core in ("app.py", "launch_amvfx.py", "requirements.txt",
                     "desktop/main.js", "installer/install.py",
                     "amvfx/__init__.py"):
            if core not in skip:
                z.writestr("AMVFX-main/" + core, "# new\n")
    return str(path)


def _installed(tmp_path):
    app = tmp_path / "app"
    (app / "desktop").mkdir(parents=True)
    (app / "VERSION").write_text("0.1.0\n")
    (app / "app.py").write_text("# old\n")
    (app / "desktop" / "main.js").write_text("old")
    (app / "AE").mkdir()
    (app / "AE" / "panel.jsx").write_text("// old panel")
    (app / "README.md").write_text("old readme")
    return app


def test_partial_archive_refused_install_untouched(tmp_path):
    app = _installed(tmp_path)
    z = tmp_path / "partial.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("AMVFX-main/VERSION", "9.9.9\n")
        f.writestr("AMVFX-main/amvfx/__init__.py", "")
    with pytest.raises(RuntimeError, match="incomplete"):
        updater.apply_update(str(app), source=str(z),
                             log=lambda m: None)
    assert (app / "app.py").read_text() == "# old\n"
    assert (app / "AE" / "panel.jsx").exists()
    assert (app / "VERSION").read_text().strip() == "0.1.0"


def test_absent_noncore_item_kept_not_deleted(tmp_path):
    app = _installed(tmp_path)
    logs = []
    z = _core_zip(tmp_path / "u.zip")  # no AE/, no README.md
    assert updater.apply_update(str(app), source=z,
                                log=logs.append) == "9.9.9"
    assert (app / "app.py").read_text() == "# new\n"
    # Absent from the archive: installed copies survive, named.
    assert (app / "AE" / "panel.jsx").read_text() == "// old panel"
    assert (app / "README.md").read_text() == "old readme"
    assert any("no AE" in m for m in logs), logs


# -------------------------------------------------------- stage fringe

def test_place_character_no_dark_fringe():
    char = np.zeros((2, 2, 3), np.float32)
    char[:, 0] = (1.0, 0.0, 0.0)          # opaque red | transparent
    alpha = np.zeros((2, 2), np.float32)  # black (stored RGB)
    alpha[:, 0] = 1.0
    placed = character_stage.place_character(
        char, alpha, (4, 8), scale=1.0, center_x=0.5, bottom_y=1.0)
    a, rgb = placed["alpha"], placed["rgb"]
    edge = (a > 0.05) & (a < 0.95)
    assert edge.any()
    # Straight red stays 1.0 wherever alpha > 0 (was 0.75/0.25).
    assert np.allclose(rgb[..., 0][edge], 1.0, atol=1e-5), \
        (rgb[..., 0], a)


def test_place_depth_stays_straight():
    depth = np.zeros((2, 2, 3), np.float32)
    depth[:, 0] = 0.8
    alpha = np.zeros((2, 2), np.float32)
    alpha[:, 0] = 1.0
    placed = character_stage.place_character(
        depth, alpha, (4, 8), scale=1.0, center_x=0.5,
        bottom_y=1.0, premultiply=False)
    a, rgb = placed["alpha"], placed["rgb"][..., 0]
    edge = (a > 0.05) & (a < 0.95)
    assert edge.any()
    # Straight resize: depth value scales with coverage, it is
    # NOT un-premultiplied back to 0.8 at the edge.
    assert (rgb[edge] < 0.8).all()


# --------------------------------------------------------- specular F0

def test_specular_derived_matches_supplied_pass():
    size = 16
    grey = np.full((size, size, 3), 0.5, np.float32)
    metallic = np.ones((size, size), np.float32)
    # What the pipeline now stores: linear F0, sRGB-encoded.
    stored = geometry.linear_to_srgb(geometry.specular_f0(
        geometry.srgb_to_linear(grey), metallic))
    base = {"basecolor": grey, "metallic": metallic,
            "roughness": np.full((size, size), 0.25, np.float32),
            "normal": np.tile(
                np.array([0.5, 0.5, 1.0], np.float32),
                (size, size, 1)),
            "depth": np.full((size, size), 0.5, np.float32),
            "ao": np.ones((size, size), np.float32)}
    settings = relight.RelightSettings()
    derived = relight.relight_frame(grey, dict(base), settings)
    supplied = relight.relight_frame(
        grey, {**base, "specular": stored}, settings)
    assert np.allclose(derived, supplied, atol=2 / 255), \
        (derived.mean(), supplied.mean())


def test_dielectric_f0_round_trips():
    albedo = np.full((2, 2, 3), 0.5, np.float32)
    stored = geometry.linear_to_srgb(geometry.specular_f0(
        geometry.srgb_to_linear(albedo),
        np.zeros((2, 2), np.float32)))
    back = geometry.srgb_to_linear(stored)
    assert np.allclose(back, 0.04, atol=1e-6), back


# --------------------------------------------------------------- ffmpeg

def test_nonexecutable_ffmpeg_not_accepted(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(stat.S_IRUSR | stat.S_IWUSR)   # no exec bit
    monkeypatch.setenv("AMVFX_FFMPEG", str(fake))
    assert ffmpeg_tools.find_ffmpeg() != str(fake)


def test_encode_permission_error_is_honest(tmp_path, monkeypatch):
    fake = tmp_path / "ffmpeg"
    fake.write_text("not a binary")
    fake.chmod(stat.S_IRUSR | stat.S_IWUSR)
    monkeypatch.setattr(
        ffmpeg_tools, "ensure_ffmpeg", lambda *a, **k: str(fake))
    out = tmp_path / "out.mp4"
    assert io_utils._run_ffmpeg(["ffmpeg", "-y", str(out)],
                                str(out)) is False
    assert "could not be launched" in io_utils.last_encode_error()
