"""Output naming robustness: Windows + long filenames (v0.124.0).

Regressions (verified pre-fix): the default job folder was the raw
source stem + "_amvfx" -- a 250-char stem made a 256-char component
(creation failed at export, after the whole generate), a 200-char
accented stem was 406 UTF-8 bytes, illegal-on-Windows characters and
whitespace/dot stems passed straight through; preflight said OK for
an explicit folder named CON, "job. ", "a<b", a 260-char component,
"" and "/"; and the version collision policy appended "_2" past the
255 limit (254 -> 256).
"""
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from amvfx import (desktop_api, naming, output_module as om,  # noqa: E402
                   pipeline, preflight)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fits(name):
    return (len(name.encode("utf-16-le")) // 2 <= 255
            and len(name.encode("utf-8")) <= 255)


# --- derived default job folder ------------------------------------------

def test_safe_names_unchanged_for_existing_jobs():
    # Byte-for-byte: existing folders/resume must keep hitting.
    assert naming.default_job_dir("/clips/shot01.mp4") == \
        "/clips/shot01_amvfx"
    assert naming.default_job_dir("/clips/my clip (final).mov") == \
        "/clips/my clip (final)_amvfx"
    assert naming.default_job_dir(r"C:\clips\shot01.mp4") == \
        r"C:\clips\shot01_amvfx"
    # CON as a stem is fine: the _amvfx suffix un-reserves it.
    assert naming.default_job_name("/clips/CON.mp4") == "CON_amvfx"


def test_long_stems_truncated_with_hash_not_merged():
    a = naming.default_job_name("/c/" + "a" * 250 + ".mp4")
    b = naming.default_job_name("/c/" + "a" * 249 + "b.mp4")
    assert len(a) <= naming.JOB_FOLDER_MAX and _fits(a)
    assert a != b  # same truncated prefix, different hash
    assert a.endswith("_amvfx") and b.endswith("_amvfx")
    # Deterministic.
    assert a == naming.default_job_name("/c/" + "a" * 250 + ".mp4")


def test_unicode_stem_bounded_in_bytes_and_units():
    name = naming.default_job_name("/c/" + "é" * 200 + ".mp4")
    assert len(name.encode("utf-8")) <= naming.JOB_FOLDER_MAX
    assert _fits(name)
    emoji = naming.default_job_name("/c/" + "\U0001F600" * 150 + ".mp4")
    assert _fits(emoji)
    assert len(emoji.encode("utf-8")) <= naming.JOB_FOLDER_MAX


def test_illegal_and_control_chars_sanitised_distinctly():
    a = naming.default_job_name("/c/a:b*c?.mp4")
    b = naming.default_job_name("/c/a?b*c:.mp4")
    for name in (a, b):
        assert not set(name) & set('<>:"/\\|?*')
    assert a != b  # cleaning must not merge two different clips
    ctrl = naming.default_job_name("/c/a\x01b\x7f.mp4")
    assert "\x01" not in ctrl and "\x7f" not in ctrl


def test_empty_whitespace_dot_stems_get_real_folder():
    for src in ("/c/   .mp4", "/c/...mp4", "/c/.mp4", "/c/..mp4"):
        name = naming.default_job_name(src)
        assert name.endswith("_amvfx") and name[0] not in " .", src
    # Distinct junk stems stay distinct.
    assert naming.default_job_name("/c/   .mp4") != \
        naming.default_job_name("/c/.mp4")
    hidden = naming.default_job_name("/c/.hidden.mp4")
    assert not hidden.startswith(".")


def test_reserved_device_names():
    for raw in ("CON", "con", "PRN.txt", "aux.mp4", "NUL", "COM1",
                "lpt9.png", "CONIN$", "com0"):
        safe = naming.safe_component(raw)
        assert not naming._is_reserved(safe), raw
    # Reserved fix must not collide with the literal underscored name.
    assert naming.safe_component("CON") != naming.safe_component("CON_")


def test_look_default_path_sanitised():
    path = naming.default_look_path("/c/" + "x" * 250 + ".png")
    assert path.endswith("_look.png")
    assert len(os.path.basename(path)) <= naming.JOB_FOLDER_MAX
    assert naming.default_look_path("/c/shot.png") == "/c/shot_look.png"


# --- explicit output path validation --------------------------------------

@pytest.mark.parametrize("out,needle", [
    ("", "empty"),
    ("   ", "empty"),
    ("/", "root"),
    (r"C:\ ", "root"),
    ("/tmp/CON", "reserved Windows device"),
    ("/tmp/con.txt", "reserved Windows device"),
    ("/tmp/COM1", "reserved Windows device"),
    ("/tmp/job.", "ends with a dot/space"),
    ("/tmp/job ", "ends with a dot/space"),
    ("/tmp/a<b", "Windows forbids"),
    ("/tmp/" + "x" * 260, "255"),
    (r"C:\clips\NUL", "reserved Windows device"),
])
def test_validate_output_path_rejects(out, needle):
    errors, _warnings = naming.validate_output_path(out)
    assert errors and needle in " ".join(errors), out


def test_validate_output_path_accepts_normal_and_traversal_choice():
    # Absolute / .. explicit paths are the user's choice, not a bug.
    for out in ("/tmp/clip_amvfx", "../job", "relative/job_2",
                r"C:\Users\john\clips\shot_amvfx", "/tmp/my clip_amvfx"):
        errors, _ = naming.validate_output_path(out)
        assert not errors, (out, errors)


def test_existing_exotic_parent_is_warning_not_error(tmp_path):
    parent = tmp_path / "a:b"  # legal here, illegal on Windows
    parent.mkdir()
    errors, warnings = naming.validate_output_path(
        str(parent / "job_amvfx"))
    assert not errors and warnings


def test_version_suffix_never_passes_limit(tmp_path):
    base = tmp_path / ("y" * 254)
    base.mkdir()
    (base / "f.txt").write_text("taken")
    resolved = om.resolve_output_dir(str(base), "version",
                                     pipeline.ALL_PASSES)
    name = os.path.basename(resolved)
    assert len(name) <= 255 and _fits(name) and name.endswith("_2")
    assert resolved != str(base)


# --- preflight / pipeline integration -------------------------------------

def _tiny_png(path):
    import cv2
    cv2.imwrite(str(path), np.zeros((4, 4, 3), np.uint8))
    return str(path)


def test_preflight_rejects_bad_names_and_previews_output(tmp_path):
    src = _tiny_png(tmp_path / "x.png")
    for out in (str(tmp_path / "CON"), str(tmp_path / "job. "), "",
                str(tmp_path / ("x" * 260))):
        rep = preflight.check_generate(src, out, passes=["source"])
        assert not rep["ok"], out
    resolved = om.resolve(src, output_mode="sequence")
    out = str(tmp_path / "x_amvfx")
    rep = preflight.check_generate(src, out, passes=["source"],
                                   output=resolved)
    assert rep["ok"], rep["errors"]
    preview = rep["info"]["output_preview"]
    assert preview["output_dir"] == out
    assert preview["job_folder"] == "x_amvfx"
    assert "source/frame_0000.png" in preview["example_files"]
    assert out in preflight.summary_line(rep)


def test_pipeline_rejects_bad_output_before_decode(tmp_path):
    # Nonexistent input + bad output: naming error wins, proving the
    # check runs before any decode/model work.
    with pytest.raises(ValueError, match="reserved Windows device"):
        pipeline.run(str(tmp_path / "nope.png"),
                     str(tmp_path / "CON"), passes=["source"])


def test_pipeline_manifest_records_actual_job_folder(tmp_path):
    src = _tiny_png(tmp_path / "shot.png")
    out = str(tmp_path / "shot_amvfx")
    manifest = pipeline.run(src, out, passes=["source"])
    assert manifest["exports"]["job_folder"] == "shot_amvfx"
    assert manifest["output_dir"] == out
    on_disk = json.loads((tmp_path / "shot_amvfx" / "manifest.json")
                         .read_text())
    assert on_disk["exports"]["job_folder"] == "shot_amvfx"


def test_desktop_preflight_preview_is_resolved_folder(tmp_path):
    src = _tiny_png(tmp_path / ("a" * 250 + ".png"))
    code, payload = desktop_api.handle(
        "POST", "/api/preflight", {"input": src, "passes": ["source"]})
    assert code == 200, payload
    preview = payload["info"]["output_preview"]
    folder = preview["job_folder"]
    assert len(folder) <= naming.JOB_FOLDER_MAX
    assert folder.endswith("_amvfx")
    assert preview["output_dir"].endswith(folder)
    assert "source/frame_0000.png" in preview["example_files"]


def test_ae_panels_mirror_sanitizer():
    # Contract: every AE surface deriving the default folder carries
    # the same FNV-1a sanitizer as amvfx/naming.py (hash parity was
    # verified against node for the audit cases).
    for rel in ("AE/cep-extension/client/main.js",
                "AE/cep-extension/host/AMVFX_Host.jsx",
                "AE/AMVFX_Panel.jsx"):
        text = open(os.path.join(ROOT, rel)).read()
        assert "amvfxSafeJobName" in text, rel
        assert "0x811c9dc5" in text and "0x01000193" in text, rel
        assert 'base + "_amvfx"' not in text, rel
