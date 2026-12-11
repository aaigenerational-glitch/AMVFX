"""Image depth truth (v0.135.0): float/16-bit stills across tabs.

A 32-bit float TIFF loaded near-black in Stage/Relight (scaled by
255), was refused by Generate/preflight, and a 32-bit integer TIFF
crashed Stage with a raw cv2.error. One shared normaliser now.
"""
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from amvfx import io_utils, preflight, relight  # noqa: E402


def _write(tmp_path, name, arr):
    p = str(tmp_path / name)
    assert cv2.imwrite(p, arr)
    return p


def test_float_tiff_loads_at_value_not_near_black(tmp_path):
    # BGR on disk: blue .25, green .5, red .75 -> RGB reversed.
    arr = np.zeros((4, 5, 3), np.float32)
    arr[:] = (0.25, 0.5, 0.75)
    p = _write(tmp_path, "f.tif", arr)
    rgb = io_utils.load_image(p)
    assert rgb[0, 0] == pytest.approx([0.75, 0.5, 0.25], abs=1e-6)
    rgb2, alpha = io_utils.load_image_rgba(p)
    assert rgb2[0, 0] == pytest.approx([0.75, 0.5, 0.25], abs=1e-6)
    assert alpha[0, 0] == 1.0


def test_float_rgba_and_gray_tiff(tmp_path):
    arr = np.full((3, 3, 4), 0.5, np.float32)
    arr[:, :, 3] = 0.25
    p = _write(tmp_path, "fa.tif", arr)
    rgb, alpha = io_utils.load_image_rgba(p)
    assert rgb[0, 0] == pytest.approx([0.5, 0.5, 0.5], abs=1e-6)
    assert alpha[0, 0] == pytest.approx(0.25, abs=1e-6)
    g = _write(tmp_path, "g.tif", np.full((3, 3), 0.5, np.float32))
    assert io_utils.load_image(g)[0, 0] == pytest.approx(
        [0.5, 0.5, 0.5], abs=1e-6)


def test_float_out_of_range_clipped_nan_zero(tmp_path):
    arr = np.array([[[2.0, -1.0, np.nan]]], np.float32)
    p = _write(tmp_path, "hdr.tif", arr)
    rgb = io_utils.load_image(p)
    assert rgb[0, 0] == pytest.approx([0.0, 0.0, 1.0], abs=1e-6)
    probe = io_utils.probe_image(p)
    assert probe["depth"] == "32-bit float"
    assert probe["float_out_of_range"] is True


def test_16bit_precision_preserved(tmp_path):
    # 32768/65535 = 0.5000076; 8-bit quantisation gave 128/255.
    p = _write(tmp_path, "u.png", np.full((2, 2, 3), 32768, np.uint16))
    assert io_utils.load_image(p)[0, 0, 0] == pytest.approx(
        32768 / 65535, abs=1e-7)
    assert io_utils.probe_image(p)["depth"] == "16-bit"


def test_int32_tiff_clean_error_everywhere(tmp_path):
    p = _write(tmp_path, "i.tif", np.full((3, 3, 3), 100000, np.int32))
    with pytest.raises(RuntimeError, match="unsupported pixel type"):
        io_utils.load_image(p)
    with pytest.raises(RuntimeError, match="unsupported pixel type"):
        io_utils.load_image_rgba(p)
    report = preflight.check_generate(p, str(tmp_path / "out"))
    assert not report["ok"]
    assert any("unsupported pixel type" in e for e in report["errors"])


def test_preflight_accepts_float_tiff_with_depth_and_warning(tmp_path):
    arr = np.full((6, 8, 3), 0.5, np.float32)
    p = _write(tmp_path, "ok.tif", arr)
    report = preflight.check_generate(p, str(tmp_path / "out"))
    assert report["info"]["input_depth"] == "32-bit float"
    assert report["info"]["resolution"] == [8, 6]
    assert not any("could not decode" in e for e in report["errors"])
    hdr = _write(tmp_path, "hdr2.tif", np.full((6, 8, 3), 2.0, np.float32))
    report2 = preflight.check_generate(hdr, str(tmp_path / "out2"))
    assert any("clipped to 0-1" in w for w in report2["warnings"])


def test_relight_decode_float_and_unsupported():
    assert relight._decode(np.full((2, 2, 3), 0.5, np.float32))[0, 0, 0] \
        == pytest.approx(0.5, abs=1e-6)
    # Unsupported type holds its slot as corrupt (None), never crashes.
    assert relight._decode(np.full((2, 2, 3), 7, np.int32)) is None
    assert relight._decode(None) is None
    # Gray+alpha layout no longer falls into the BGR branch.
    la = np.dstack([np.full((2, 2), 128, np.uint8),
                    np.full((2, 2), 64, np.uint8)])
    rgb, alpha, _ = io_utils.normalise_decoded(la)
    assert rgb[0, 0, 0] == pytest.approx(128 / 255, abs=1e-6)
    assert alpha[0, 0] == pytest.approx(64 / 255, abs=1e-6)
