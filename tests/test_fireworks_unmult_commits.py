"""v0.97.0: fireworks look field + Fireworks Night built-in,
Unmult plugin preset, recent_commits payload-type fix."""
import json

import numpy as np

from amvfx import ae_plugins, looks, updater


def test_fireworks_bright_deterministic_seed_moves():
    flat = np.full((160, 200, 3), 0.05, dtype=np.float32)
    out = looks.apply_look(flat, looks.Look("T", fireworks=1.0))
    assert out.mean() > 0.06
    # Bursts sit in the upper frame: top half gains more.
    assert out[:80].mean() > out[80:].mean()
    again = looks.apply_look(flat, looks.Look("T", fireworks=1.0))
    assert np.array_equal(out, again)
    moved = looks.apply_look(flat, looks.Look("T", fireworks=1.0),
                             seed=7)
    assert not np.array_equal(out, moved)
    weak = looks.apply_look(flat, looks.Look("T", fireworks=0.1))
    assert (weak - 0.05).sum() < (out - 0.05).sum()
    odd = np.full((37, 53, 3), 0.1, dtype=np.float32)
    assert looks.apply_look(
        odd, looks.Look("T", fireworks=0.7)).shape == odd.shape
    tiny = np.full((1, 1, 3), 0.1, dtype=np.float32)
    assert np.isfinite(looks.apply_look(
        tiny, looks.Look("T", fireworks=1.0))).all()


def test_fireworks_night_builtin_and_old_custom_look_loads():
    assert "Fireworks Night" in looks.look_names()
    assert len(looks.BUILTIN_LOOKS) == 72
    look = looks.builtin_look("Fireworks Night")
    assert look.fireworks > 0 and looks.has_spatial(look)
    old = looks.Look.from_dict({"name": "Old", "comets": 0.3})
    assert old.fireworks == 0.0 and old.comets == 0.3
    assert looks.Look("T", fireworks=9).validated().fireworks == 1.0


def test_fireworks_stripped_from_cube_lut():
    lut = looks.make_lut(looks.Look("T", fireworks=1.0), size=5)
    plain = looks.make_lut(looks.Look("T"), size=5)
    assert np.allclose(lut, plain)


def test_unmult_unlocks_black_bg_composite():
    effects = [{"displayName": "Unmult",
                "matchName": "Unmult",
                "category": "RG Keying", "version": "13"},
               {"displayName": "Deep Glow",
                "matchName": "Deep Glow",
                "category": "Plugin Everything", "version": "1"}]
    det = ae_plugins.detect(effects)
    assert det["unmult"]["detected"]
    avail = ae_plugins.preset_availability(det)["unmult-black-bg"]
    assert avail["available"] and avail["via"] == ["unmult"]
    assert [s["plugin"] for s in avail["steps"]] == [
        "unmult", "deep-glow"]
    locked = ae_plugins.preset_availability(
        ae_plugins.detect([]))["unmult-black-bg"]
    assert not locked["available"]
    assert "Unmult" in locked["needs_message"]


def test_recent_commits_survives_wrong_field_types(monkeypatch):
    # A payload with non-string sha/message/date or non-dict
    # commit/committer used to crash recent_commits, breaking its
    # "never raises, returns [] / best effort" promise.
    payload = [
        {"sha": 1234567, "commit": "not-a-dict"},
        {"sha": "abcdef123456",
         "commit": {"message": 42, "committer": "nope"}},
        {"sha": "1234567890",
         "commit": {"message": "real subject\n\nbody",
                    "committer": {"date": 20261211}}},
        "not-a-dict",
        {"commit": {"message": "no sha",
                    "committer": {"date": "2026-12-11"}}},
    ]
    monkeypatch.setattr(
        updater, "_fetch",
        lambda url: json.dumps(payload).encode())
    got = updater.recent_commits(limit=5)
    assert got[0] == {"sha": "", "message": "", "date": ""}
    assert got[1] == {"sha": "abcdef1", "message": "", "date": ""}
    assert got[2] == {"sha": "1234567",
                      "message": "real subject", "date": ""}
    assert got[3] == {"sha": "", "message": "no sha",
                      "date": "2026-12-11"}
