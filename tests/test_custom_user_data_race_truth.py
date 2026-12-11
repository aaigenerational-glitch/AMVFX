"""Custom preset/look writes must compose under concurrency.

The engine is a ThreadingHTTPServer.  Settings patches were locked
in v0.171.0, but custom presets/looks (kept-forever user data) were
still unlocked read-modify-write: two overlapping saves each loaded
the same base dict and the later write silently dropped the other
preset/look.  Same for an extension toggle racing a settings patch.
"""
import copy
import threading

import pytest

from amvfx import settings


@pytest.fixture(autouse=True)
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))


def _race(monkeypatch, attr, calls):
    """Run calls concurrently, forcing both writers to reach the
    write step together when the code lets them (pre-fix).  Post-fix
    the lock serialises them, so the barrier times out for the
    first writer and the second proceeds after it."""
    orig = getattr(settings, attr)
    barrier = threading.Barrier(len(calls))

    def gated(*args, **kwargs):
        try:
            barrier.wait(timeout=1.0)
        except threading.BrokenBarrierError:
            pass
        return orig(*args, **kwargs)

    monkeypatch.setattr(settings, attr, gated)
    errors = []

    def run(fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(fn,))
               for fn in calls]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads)
    assert errors == []


def test_concurrent_preset_saves_both_survive(monkeypatch):
    _race(monkeypatch, "_write_custom_presets", [
        lambda: settings.save_custom_preset("Alpha", {"a": 1}),
        lambda: settings.save_custom_preset("Beta", {"b": 2}),
    ])
    assert sorted(settings.load_custom_presets()) == ["Alpha", "Beta"]


def test_concurrent_look_saves_both_survive(monkeypatch):
    _race(monkeypatch, "_write_custom_looks", [
        lambda: settings.save_custom_look({"name": "Warm A"}),
        lambda: settings.save_custom_look({"name": "Warm B"}),
    ])
    assert sorted(settings.load_custom_looks()) == ["Warm A", "Warm B"]


def test_preset_delete_racing_save_keeps_the_save(monkeypatch):
    settings.save_custom_preset("Old", {"x": 0})
    _race(monkeypatch, "_write_custom_presets", [
        lambda: settings.delete_custom_preset("Old"),
        lambda: settings.save_custom_preset("New", {"y": 1}),
    ])
    assert sorted(settings.load_custom_presets()) == ["New"]


def test_extension_toggle_racing_settings_patch_both_survive(
        monkeypatch):
    orig = settings._atomic_write_json
    barrier = threading.Barrier(2)

    def gated(path, data):
        if path.endswith("settings.json"):
            try:
                barrier.wait(timeout=1.0)
            except threading.BrokenBarrierError:
                pass
        return orig(path, data)

    monkeypatch.setattr(settings, "_atomic_write_json", gated)
    errors = []

    def run(fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=run, args=(
            lambda: settings.set_extension_enabled("ae-cep", False),)),
        threading.Thread(target=run, args=(
            lambda: settings.update_settings({"theme": "neon"}),)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert errors == []
    saved = settings.load_settings()
    assert saved["theme"] == "neon"
    assert saved["extensions_enabled"]["ae-cep"] is False


def test_duplicate_custom_preset_names_and_copies():
    original = {"lights": [{"intensity": 1.5}], "exposure": 0.25}
    settings.save_custom_preset("Mine", copy.deepcopy(original))
    presets, name = settings.duplicate_custom_preset("mine")
    assert name == "Mine copy"
    assert presets[name] == original
    presets, name2 = settings.duplicate_custom_preset("Mine")
    assert name2 == "Mine copy 2"
    # The copy is independent data, and the original is untouched.
    presets[name]["lights"][0]["intensity"] = 9
    assert settings.load_custom_presets()["Mine"] == original
    with pytest.raises(ValueError, match="no custom preset"):
        settings.duplicate_custom_preset("Nope")


def test_duplicate_long_preset_name_stays_within_limit():
    long_name = "x" * 80
    settings.save_custom_preset(long_name, {"a": 1})
    _presets, name = settings.duplicate_custom_preset(long_name)
    assert len(name) <= 80
    assert name.endswith(" copy")


def test_duplicate_preset_via_api_and_desktop_button():
    from amvfx import desktop_api
    settings.save_custom_preset("Mine", {"exposure": 1})
    status, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"duplicate": "Mine"})
    assert status == 200
    assert payload["saved"] == "Mine copy"
    assert sorted(payload["custom_presets"]) == ["Mine", "Mine copy"]
    status, payload = desktop_api.handle(
        "POST", "/api/custom-preset", {"duplicate": "Ghost"})
    assert status == 400
    assert "no custom preset" in payload["error"]
    app_js = open("desktop/renderer/app.js", encoding="utf-8").read()
    assert "data-duplicate-preset" in app_js
    assert "{ duplicate: presetName }" in app_js
