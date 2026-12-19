"""Anchor bundle 2026-12-15: update-path truth.

Core workflow: update in place (check -> download -> swap ->
host-extension sync) without losing user data or lying about
what happened. Defects pinned here, each reproduced before fix:

- next_check_due crashed on NaN/inf settings values (JSON allows
  both literals): int(inf) OverflowError, int(nan) ValueError.
- check_for_update treated a garbage/empty VERSION response
  (proxy HTML) as "latest" and reported up-to-date.
- apply_update silently downgraded to an older archive, and a
  corrupt archive VERSION reported the *installed* version as
  the new one (local_version fallback).
- host_extensions._same_tree/_same_file let filecmp OSError
  escape sync_host_extensions, breaking its never-raises promise.
- installer: garbage latest read as "installer is current";
  downloaded payload older than bundled was accepted as update.
"""
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from amvfx import host_extensions, updater  # noqa: E402


def _zip(path, version_bytes):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AMVFX-main/VERSION", version_bytes)
        z.writestr("AMVFX-main/amvfx/__init__.py",
                   "__version__ = '0.0.0'\n")
        for core in ("app.py", "launch_amvfx.py", "requirements.txt",
                     "desktop/main.js", "installer/install.py"):
            z.writestr("AMVFX-main/" + core, "# core\n")


def _app(td, version="0.200.0"):
    app = os.path.join(td, "app")
    os.makedirs(os.path.join(app, "amvfx"))
    with open(os.path.join(app, "VERSION"), "w") as f:
        f.write(version + "\n")
    with open(os.path.join(app, "amvfx", "__init__.py"), "w") as f:
        f.write(f"__version__ = '{version}'\n")
    return app


def test_next_check_due_non_finite():
    for settings in ({"last_update_check": float("nan")},
                     {"last_update_check": float("inf")},
                     {"last_update_check": float("-inf")},
                     {"update_interval_hours": float("inf")},
                     {"update_interval_hours": float("nan")}):
        due, wait = updater.next_check_due(settings, 1_000_000)
        assert isinstance(due, bool) and wait >= 0, settings
    # Normal behaviour unchanged.
    due, wait = updater.next_check_due(
        {"last_update_check": 0, "update_interval_hours": 24}, 100)
    assert due is False and wait == 24 * 3600 - 100
    print("PASS test_next_check_due_non_finite")


def test_is_version_text():
    for good in ("0.200.0", "v1.2", "1.2.3-rc1", "1.2+build5"):
        assert updater.is_version_text(good), good
    for bad in ("", "<html>proxy</html>", "0.200.x", "version",
                "\ufffd\ufffd", "1..2"):
        assert not updater.is_version_text(bad), bad
    print("PASS test_is_version_text")


def test_check_garbage_remote_version():
    orig = updater._fetch
    try:
        for body in (b"<html>proxy error</html>", b"", b"  \n"):
            updater._fetch = lambda url, b=body: b
            info = updater.check_for_update(".")
            assert info["error"], body
            assert info["latest"] is None
            assert info["update_available"] is False
        updater._fetch = lambda url: b"999.0.0\n" \
            if url.endswith("/VERSION") else b"[]"
        info = updater.check_for_update(".")
        assert info["error"] is None and info["update_available"]
    finally:
        updater._fetch = orig
    print("PASS test_check_garbage_remote_version")


def test_apply_refuses_downgrade_and_corrupt():
    with tempfile.TemporaryDirectory() as td:
        app = _app(td)
        for name, vb in (("old.zip", b"0.150.0\n"),
                         ("bad.zip", b"\xff\xfe\x00binary"),
                         ("empty.zip", b"")):
            z = os.path.join(td, name)
            _zip(z, vb)
            try:
                updater.apply_update(app, source=z,
                                     log=lambda m: None,
                                     skip_extensions=True)
                raise AssertionError(f"{name} should be refused")
            except RuntimeError:
                pass
            with open(os.path.join(app, "VERSION")) as f:
                assert f.read().strip() == "0.200.0", name
    print("PASS test_apply_refuses_downgrade_and_corrupt")


def test_apply_equal_is_repair_newer_is_update():
    with tempfile.TemporaryDirectory() as td:
        app = _app(td)
        z = os.path.join(td, "same.zip")
        _zip(z, b"0.200.0\n")
        logs = []
        assert updater.apply_update(app, source=z, log=logs.append,
                                    skip_extensions=True) == "0.200.0"
        assert any("Reinstalled" in m for m in logs), logs
        z2 = os.path.join(td, "new.zip")
        _zip(z2, b"0.201.0\n")
        logs = []
        assert updater.apply_update(app, source=z2, log=logs.append,
                                    skip_extensions=True) == "0.201.0"
        assert any("Updated AMVFX in place -> v0.201.0" in m
                   for m in logs), logs
    print("PASS test_apply_equal_is_repair_newer_is_update")


def test_same_tree_filecmp_oserror_is_differs():
    orig = host_extensions.filecmp.cmp

    def boom(*a, **k):
        raise PermissionError(13, "Permission denied")

    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "src")
        dst = os.path.join(td, "dst")
        os.makedirs(src)
        os.makedirs(dst)
        for d in (src, dst):
            with open(os.path.join(d, "a.txt"), "w") as f:
                f.write("x")
        host_extensions.filecmp.cmp = boom
        try:
            assert host_extensions._same_tree(src, dst) is False
            assert host_extensions._same_file(
                os.path.join(src, "a.txt"),
                os.path.join(dst, "a.txt")) is False
        finally:
            host_extensions.filecmp.cmp = orig
        assert host_extensions._same_tree(src, dst) is True
    print("PASS test_same_tree_filecmp_oserror_is_differs")


def test_installer_version_truth():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "amvfx_installer_truth",
        os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "installer", "install.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod._looks_like_version("0.200.0")
    assert not mod._looks_like_version("<html>proxy</html>")
    assert not mod._looks_like_version("")
    with tempfile.TemporaryDirectory() as td:
        with open(os.path.join(td, "VERSION"), "wb") as f:
            f.write(b"\xff\xfe\x00binary")
        old = mod.PAYLOAD
        mod.PAYLOAD = td
        try:
            assert mod.payload_version() == "0.0.0"
        finally:
            mod.PAYLOAD = old
    print("PASS test_installer_version_truth")


if __name__ == "__main__":
    test_next_check_due_non_finite()
    test_is_version_text()
    test_check_garbage_remote_version()
    test_apply_refuses_downgrade_and_corrupt()
    test_apply_equal_is_repair_newer_is_update()
    test_same_tree_filecmp_oserror_is_differs()
    test_installer_version_truth()
    print("ALL PASS")
