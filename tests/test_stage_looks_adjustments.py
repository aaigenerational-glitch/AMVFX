"""Stage & Looks settings truth (v0.133.0).

Stage numbers from the desktop API / CLI were clamped silently, and
a huge JSON int (10**400) crashed _finite with a raw OverflowError
past the desktop handler's clean-400 catch; strings/bools/bytes
float()-coerced into real settings. Look values clamped silently
on import/save. Now: type traps refused plainly, huge ints clamp
by sign, and every clamp is reported (placement/composite
adjustments, Look.adjustments, desktop warnings, CLI report).
"""
import numpy as np
import pytest

from amvfx import character_stage as cs
from amvfx.looks import BUILTIN_LOOKS, Look

CHAR = np.zeros((10, 10, 3), np.float32)
ALPHA = np.ones((10, 10), np.float32)


def test_huge_int_stage_values_clamp_instead_of_overflow():
    placed = cs.place_character(CHAR, ALPHA, (20, 20), scale=10 ** 400,
                                center_x=-(10 ** 400))
    assert placed["placement"]["scale"] == 4.0
    assert placed["placement"]["center_x"] == -1.0
    notes = placed["placement"]["adjustments"]
    assert any("scale is far outside" in n for n in notes)
    assert any("center_x is far outside" in n for n in notes)
    result = cs.composite(CHAR, ALPHA, CHAR, shadow_opacity=10 ** 400,
                          shadow_softness=10 ** 400,
                          rim_strength=-(10 ** 400))
    assert any("shadow_opacity is far outside" in n
               for n in result["adjustments"])
    assert cs.placement_for_depth(10 ** 400)["scale"] == pytest.approx(1.2)


@pytest.mark.parametrize("bad", ["0.5", b"0.5", True, np.True_,
                                 np.array([0.5]), bytearray(b"0.5")])
def test_stage_type_traps_refused_plainly(bad):
    with pytest.raises(ValueError, match="scale must be a number"):
        cs.place_character(CHAR, ALPHA, (20, 20), scale=bad)
    with pytest.raises(ValueError, match="must be a number"):
        cs.contact_shadow(ALPHA, opacity=bad)


def test_stage_clamps_reported_and_in_range_quiet():
    placed = cs.place_character(CHAR, ALPHA, (20, 20), scale=100,
                                center_x=99, bottom_y=-99)
    notes = placed["placement"]["adjustments"]
    assert any("scale 100 is outside the allowed range 0.05..4; "
               "using 4" in n for n in notes)
    assert any("center_x 99" in n for n in notes)
    assert any("bottom_y -99" in n for n in notes)
    quiet = cs.place_character(CHAR, ALPHA, (20, 20), scale=0.9)
    assert quiet["placement"]["adjustments"] == []
    result = cs.composite(CHAR, ALPHA, CHAR, shadow_opacity=5,
                          rim_strength=-1)
    assert any("shadow_opacity 5" in n for n in result["adjustments"])
    assert any("rim_strength -1" in n for n in result["adjustments"])
    assert cs.composite(CHAR, ALPHA, CHAR)["adjustments"] == []


def test_look_clamps_reported_builtins_and_roundtrip_clean():
    look = Look.from_dict({"name": "X", "gamma": 99, "glow": 10 ** 400,
                           "lift": 0.1})
    assert look.gamma == 3.0 and look.glow == 1.0
    assert any("gamma 99 is outside the allowed range 0.2..3; "
               "using 3" in n for n in look.adjustments)
    assert any("glow is far outside" in n for n in look.adjustments)
    # Saved format unchanged: no adjustments key, reload is clean.
    assert "adjustments" not in look.to_dict()
    assert Look.from_dict(look.to_dict()).adjustments == []
    assert all(not b.validated().adjustments for b in BUILTIN_LOOKS)
    assert Look().adjustments == []


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_desktop_stage_huge_and_clamped_values_warn_not_500(
        user_dir, tmp_path):
    from amvfx import io_utils
    from amvfx.desktop_api import handle
    char = str(tmp_path / "char.png")
    plate = str(tmp_path / "plate.png")
    io_utils.save_png(char, np.full((12, 12, 3), 0.5, np.float32))
    io_utils.save_png(plate, np.full((12, 12, 3), 0.2, np.float32))
    status, body = handle("POST", "/api/stage", {
        "character": char, "plate": plate, "scale": 10 ** 400,
        "shadow_opacity": 5})
    assert status == 200
    assert any("settings adjusted: scale is far outside" in w
               for w in body["warnings"])
    assert any("shadow_opacity 5" in w for w in body["warnings"])
    status, body = handle("POST", "/api/stage", {
        "character": char, "plate": plate, "scale": "0.5"})
    assert status == 400 and "scale must be a number" in body["error"]


def test_desktop_custom_look_import_reports_clamps(user_dir):
    from amvfx.desktop_api import handle
    status, body = handle("POST", "/api/custom-look", {"import": {
        "amvfx_look": 1,
        "look": {"name": "Imported", "gamma": 99, "glow": -2}}})
    assert status == 200
    assert any("gamma 99" in w for w in body["warnings"])
    assert any("glow -2" in w for w in body["warnings"])
    saved = [look for look in body["looks"] if look["name"] == "Imported"]
    assert saved and saved[0]["gamma"] == 3.0 and saved[0]["glow"] == 0.0
    status, body = handle("POST", "/api/custom-look", {
        "look": {"name": "Plain", "gamma": 1.1}})
    assert status == 200 and body["warnings"] == []


def test_cli_stage_reports_adjustments(user_dir, tmp_path, capsys):
    from amvfx import cli, io_utils
    char = str(tmp_path / "char.png")
    plate = str(tmp_path / "plate.png")
    out = str(tmp_path / "out.png")
    io_utils.save_png(char, np.full((12, 12, 3), 0.5, np.float32))
    io_utils.save_png(plate, np.full((12, 12, 3), 0.2, np.float32))
    assert cli.stage_main([char, plate, "-o", out, "--scale", "100",
                           "--shadow-opacity", "5"]) == 0
    captured = capsys.readouterr()
    assert "warning: settings adjusted: scale 100" in captured.err
    assert '"adjustments"' in captured.out
    assert "shadow_opacity 5" in captured.out
