"""Anchor v0.249 regression tests: pass-tool / plate overwrite and
validation hardening, CLI --list/OSError handling, and Character
Stage warp-matrix + per-option ranges."""
import json
import os

import numpy as np
import pytest

from amvfx import character_plate, character_stage as cs, cli
from amvfx import io_utils, pass_tools


def _job(tmp_path, frames=2, shape=(20, 30)):
    job = tmp_path / "job"
    rng = np.random.default_rng(9)
    for name in ("source", "alpha", "depth"):
        d = job / name
        d.mkdir(parents=True)
        for i in range(frames):
            arr = rng.random(shape + (3,) if name == "source"
                             else shape, dtype=np.float32)
            io_utils.save_png(str(d / f"frame_{i:04d}.png"), arr)
    (job / "manifest.json").write_text(
        json.dumps({"frames": frames, "fps": 24}))
    return job


def _snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


# --- pass_tools: validation before any folder exists -------------

def test_traversal_op_creates_nothing(tmp_path):
    job = _job(tmp_path)
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError):
        pass_tools.apply_to_job(str(job), "alpha", "../../evil")
    assert _snapshot(tmp_path) == before
    assert not (tmp_path / "evil").exists()


def test_bad_params_create_no_out_dir(tmp_path):
    job = _job(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        pass_tools.apply_to_job(str(job), "alpha", "gamma",
                                out_dir=str(out),
                                params={"gamma": 0})
    assert not out.exists()


@pytest.mark.parametrize("rel", [".", "alpha", "alpha/sub", "source"])
def test_pass_tool_refuses_overwriting_originals(tmp_path, rel):
    job = _job(tmp_path)
    before = _snapshot(job)
    with pytest.raises(ValueError):
        pass_tools.apply_to_job(str(job), "alpha", "invert",
                                out_dir=str(job / rel))
    assert _snapshot(job) == before


def test_pass_tool_corrupt_frame_raises_no_record(tmp_path):
    job = _job(tmp_path)
    (job / "alpha" / "frame_0001.png").write_bytes(b"not a png")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match=r"\[1\]"):
        pass_tools.apply_to_job(str(job), "alpha", "invert",
                                out_dir=str(out))
    assert not (out / "pass_tool.json").exists()
    assert not out.exists()


def test_pass_tool_all_corrupt_raises(tmp_path):
    job = _job(tmp_path, frames=1)
    (job / "alpha" / "frame_0000.png").write_bytes(b"junk")
    with pytest.raises(ValueError, match="corrupt or missing"):
        pass_tools.apply_to_job(str(job), "alpha", "invert")


def test_pass_tool_prunes_stale_frames(tmp_path):
    job = _job(tmp_path, frames=1)
    out = tmp_path / "out"
    out.mkdir()
    (out / "frame_0007.png").write_bytes(b"stale")
    (out / "keep.txt").write_text("keep")
    rec = pass_tools.apply_to_job(str(job), "alpha", "invert",
                                  out_dir=str(out))
    assert rec["frames"] == 1
    assert not (out / "frame_0007.png").exists()
    assert (out / "frame_0000.png").is_file()
    assert (out / "keep.txt").is_file()


# --- pass_tools: params + input validation ------------------------

@pytest.mark.parametrize("op_id,params", [
    ("gamma", {"gamma": 0}), ("gamma", {"gamma": -1}),
    ("gamma", {"gamma": 11}), ("gamma", {"gamma": "1.6"}),
    ("gamma", {"gamma": True}), ("gamma", {"gamma": float("nan")}),
    ("gamma", {"gamma": float("inf")}),
    ("blur", {"kernel": 0}), ("blur", {"kernel": 52}),
    ("blur", {"kernel": 2.5}),
    ("posterize", {"steps": 1}),
    ("pad_border", {"pixels": -1}), ("pad_border", {"pixels": 513}),
    ("dilate", {"iterations": -1}), ("erode", {"iterations": 51}),
    ("levels", {"black": 0.9, "white": 0.1}),
    ("threshold", {"level": 2}),
    ("brightness", {"amount": 5}),
    ("invert", {"amount": 1}),          # unknown key for this op
    ("gamma", {"gammas": 2}),           # unknown key
])
def test_bad_params_are_value_errors(op_id, params):
    a = np.full((6, 6), 0.5, np.float32)
    with pytest.raises(ValueError):
        pass_tools.apply_op(a, op_id, params)


def test_params_must_be_dict_or_none():
    a = np.full((6, 6), 0.5, np.float32)
    with pytest.raises(ValueError):
        pass_tools.apply_op(a, "gamma", [("gamma", 2)])
    assert pass_tools.apply_op(a, "gamma", None).shape == (6, 6)
    assert pass_tools.apply_op(a, "gamma", {"gamma": 2}).shape == (6, 6)


def test_apply_op_rgba_alpha_handling():
    a = np.zeros((4, 5, 4), np.float32)
    a[..., 0] = 0.2
    a[..., 3] = np.linspace(0, 1, 5, dtype=np.float32)
    out = pass_tools.apply_op(a, "alpha_from_luma")
    assert out.shape == (4, 5, 4)               # never 5 channels
    assert np.allclose(out[..., 3], 0.2 / 3, atol=1e-6)
    inv = pass_tools.apply_op(a, "invert")
    assert np.allclose(inv[..., 0], 0.8)
    assert np.allclose(inv[..., 3], a[..., 3])  # alpha untouched
    flip = pass_tools.apply_op(a, "flip_horizontal")
    assert np.allclose(flip[..., 3], a[:, ::-1, 3])  # alpha moves
    gray = pass_tools.apply_op(a, "grayscale")
    assert gray.shape == (4, 5, 4)


def test_apply_op_dtype_scaling_and_shape_refusal():
    u8 = np.array([[0, 255]], np.uint8)
    assert np.allclose(pass_tools.apply_op(u8, "invert"), [[1, 0]])
    u16 = np.array([[65535]], np.uint16)
    assert np.allclose(pass_tools.apply_op(u16, "invert"), [[0]])
    for bad in (np.zeros((4, 4, 5), np.float32),
                np.zeros((4,), np.float32),
                np.zeros((0, 4), np.float32),
                np.ones((4, 4), bool),
                np.full((4, 4), np.nan, np.float32)):
        with pytest.raises(ValueError):
            pass_tools.apply_op(bad, "invert")


# --- character_plate ----------------------------------------------

@pytest.mark.parametrize("rel", [".", "alpha", "source/sub", "depth"])
def test_plate_refuses_overwriting_originals(tmp_path, rel):
    job = _job(tmp_path)
    before = _snapshot(job)
    with pytest.raises(ValueError):
        character_plate.export_character_plate(
            str(job), out_dir=str(job / rel))
    assert _snapshot(job) == before


def test_plate_shape_mismatch_names_frame_and_shapes(tmp_path):
    job = _job(tmp_path, frames=1)
    io_utils.save_png(str(job / "alpha" / "frame_0000.png"),
                      np.zeros((10, 30), np.float32))
    out = tmp_path / "plate"
    with pytest.raises(ValueError, match=r"frame 0.*\(20, 30, 3\)"):
        character_plate.export_character_plate(str(job),
                                               out_dir=str(out))
    assert not (out / "plate.json").exists()
    assert not out.exists()


def test_plate_short_alpha_and_corrupt_raise(tmp_path):
    job = _job(tmp_path, frames=2)
    os.remove(job / "alpha" / "frame_0001.png")
    with pytest.raises(ValueError, match="missing alpha"):
        character_plate.export_character_plate(str(job))
    job2 = _job(tmp_path / "b", frames=1)
    (job2 / "source" / "frame_0000.png").write_bytes(b"junk")
    with pytest.raises(ValueError, match="corrupt or missing"):
        character_plate.export_character_plate(str(job2))


def test_plate_prunes_stale_frames(tmp_path):
    job = _job(tmp_path, frames=1)
    out = tmp_path / "plate"
    for sub in ("plate", "source", "alpha"):
        (out / sub).mkdir(parents=True)
        (out / sub / "frame_0009.png").write_bytes(b"stale")
    rec = character_plate.export_character_plate(str(job),
                                                 out_dir=str(out))
    assert rec["frames"] == 1
    for sub in ("plate", "source", "alpha"):
        assert not (out / sub / "frame_0009.png").exists()
        assert (out / sub / "frame_0000.png").is_file()


@pytest.mark.parametrize("strength", [float("nan"), float("inf"),
                                      -0.1, 1.1, "1", True])
def test_decontaminate_strength_validated(strength):
    rgb = np.full((4, 4, 3), 0.5, np.float32)
    alpha = np.full((4, 4), 0.5, np.float32)
    with pytest.raises(ValueError):
        character_plate.decontaminate(rgb, alpha, strength)
    with pytest.raises(ValueError):
        character_plate.decontaminate(rgb, np.zeros((3, 4), np.float32))


# --- CLI ------------------------------------------------------------

def test_cli_pass_tool_list_without_positionals(capsys):
    assert cli.pass_tool_main(["--list"]) == 0
    ops = json.loads(capsys.readouterr().out)
    assert len(ops) == len(pass_tools.OPS)
    assert cli.pass_tool_main([]) == 1
    assert "error" in capsys.readouterr().err


def test_cli_oserror_is_clean_exit_1(tmp_path, capsys):
    job = _job(tmp_path, frames=1)
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not a folder")
    assert cli.plate_main(
        [str(job), "-o", str(blocker / "plate")]) == 1
    assert cli.pass_tool_main(
        [str(job), "alpha", "invert", "-o",
         str(blocker / "out")]) == 1
    err = capsys.readouterr().err
    assert "error" in err and "Traceback" not in err


# --- character_stage: ranges + warp --------------------------------

def test_stage_option_ranges_cover_defaults_and_clamp():
    assert set(cs.STAGE_OPTION_RANGES) == set(cs.STAGE_OPTION_DEFAULTS)
    opts = cs.validate_stage_options({
        "opacity": 5, "scale_x": -1, "scale_y": 99,
        "rotation_deg": 999, "grain_match": -1,
        "shadow_offset_x": -999, "feather": 999,
        "character_brightness": -5, "backdrop_saturation": 9})
    assert opts["opacity"] == 1.0
    assert opts["scale_x"] == 0.1      # -1 never mirrors the warp
    assert opts["scale_y"] == 4.0
    assert opts["rotation_deg"] == 180.0
    assert opts["grain_match"] == 0.0  # negative grain used to crash
    assert opts["shadow_offset_x"] == -128.0
    assert opts["feather"] == 64.0
    assert opts["character_brightness"] == -1.0
    assert opts["backdrop_saturation"] == 2.0


def _bbox(opts, rect=(40, 60, 40, 60)):
    char = np.ones((100, 100, 3), np.float32)
    plate = np.zeros((100, 100, 3), np.float32)
    a = np.zeros((100, 100), np.float32)
    a[rect[0]:rect[1], rect[2]:rect[3]] = 1
    img = cs.composite(char, a, plate, shadow_opacity=0,
                       rim_strength=0, options=opts)["image"]
    ys, xs = np.where(img[..., 0] > 0.5)
    return ys.min(), ys.max(), xs.min(), xs.max()


def test_stage_scale_about_centre():
    assert _bbox({}) == (40, 59, 40, 59)
    y0, y1, x0, x1 = _bbox({"scale_x": 2})
    assert (y0, y1) == (40, 59) and x1 - x0 + 1 == 40
    assert abs((x0 + x1) / 2 - 49.5) <= 1      # still centred
    y0, y1, x0, x1 = _bbox({"scale_y": 2})
    assert (x0, x1) == (40, 59) and y1 - y0 + 1 == 40
    assert abs((y0 + y1) / 2 - 49.5) <= 1


def test_stage_rotation_actually_rotates():
    wide = (45, 55, 20, 80)                     # 10 tall x 60 wide
    y0, y1, x0, x1 = _bbox({"rotation_deg": 90}, wide)
    assert y1 - y0 + 1 >= 58 and x1 - x0 + 1 <= 12
    b45 = _bbox({"rotation_deg": 45}, wide)
    b10 = _bbox({"rotation_deg": 10}, wide)
    assert b45 != b10
    assert b45[1] - b45[0] > b10[1] - b10[0]    # 45 is taller


def test_stage_shadow_follows_scale():
    char = np.ones((100, 100, 3), np.float32)
    plate = np.full((100, 100, 3), 0.5, np.float32)
    a = np.zeros((100, 100), np.float32)
    a[40:60, 40:60] = 1
    widths = []
    for opts in ({}, {"scale_x": 2}):
        shadow = cs.composite(char, a, plate,
                              options=opts)["shadow"]
        xs = np.where(shadow.max(axis=0) > 0.01)[0]
        widths.append(xs.max() - xs.min() + 1)
    assert widths[1] > widths[0] + 10


def test_stage_tiny_frames_in_range_extremes():
    for h, w in ((1, 1), (2, 3)):
        char = np.full((h, w, 3), 0.8, np.float32)
        plate = np.full((h, w, 3), 0.2, np.float32)
        alpha = np.ones((h, w), np.float32)
        for opts in ({k: hi for k, (lo, hi)
                      in cs.STAGE_OPTION_RANGES.items()},
                     {k: lo for k, (lo, hi)
                      in cs.STAGE_OPTION_RANGES.items()},
                     {"grain_match": -1}):
            out = cs.composite(char, alpha, plate, options=opts)
            assert np.isfinite(out["image"]).all()
