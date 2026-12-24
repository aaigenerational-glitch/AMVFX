"""Afternoon slot (v0.289.0): desktop shell hardening + honest
timers. Anchor shipped 16:48, so per the slot rule this is
research + a small fix, not a colliding bundle.

Research (Electron official security checklist / WebPreferences
docs, cross-checked 2026-12-21): checklist items 3/4/7/5 —
context isolation, process sandboxing, restrictive CSP
(script-src 'self'), and a session permission handler (requests
are granted by default without one). backgroundThrottling
defaults true and throttles timers in background windows.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def _csp(html):
    m = re.search(r'http-equiv="Content-Security-Policy" '
                  r'content="([^"]+)"', html)
    assert m, "CSP meta missing"
    directives = {}
    for part in m.group(1).split(";"):
        bits = part.strip().split()
        if bits:
            directives[bits[0]] = bits[1:]
    return directives


def test_both_windows_pin_sandbox_and_unthrottled_timers():
    main = read("desktop", "main.js")
    # main window + installer window, explicit not default-reliant
    assert main.count("sandbox: true") == 2
    assert main.count("backgroundThrottling: false") == 2
    assert "sandbox: false" not in main
    # preload stays within the sandboxed module subset
    preload = read("desktop", "preload.js")
    requires = re.findall(r'require\("([^"]+)"\)', preload)
    assert requires == ["electron"]


def test_permission_handler_clipboard_only():
    main = read("desktop", "main.js")
    assert "setPermissionRequestHandler" in main
    assert "setPermissionCheckHandler" in main
    assert "installPermissionHandler();" in main
    for allowed in ("clipboard-read", "clipboard-sanitized-write"):
        assert allowed in main
    for denied in ("media", "geolocation", "notifications"):
        # never allow-listed (update notifications are main-process)
        assert f'permission === "{denied}"' not in main


def test_index_csp_restrictive_but_preview_capable():
    html = read("desktop", "renderer", "index.html")
    d = _csp(html)
    assert d["script-src"] == ["'self'"]
    assert d["object-src"] == ["'none'"]
    assert d["base-uri"] == ["'none'"]
    assert d["form-action"] == ["'none'"]
    # engine /file previews + canvas/blob stills must keep working
    for directive in ("img-src", "media-src", "connect-src"):
        assert "http://127.0.0.1:*" in d[directive]
    assert "data:" in d["img-src"] and "blob:" in d["img-src"]
    # no remote or eval sources anywhere
    flat = " ".join(v for vals in d.values() for v in vals)
    assert "unsafe-eval" not in flat
    assert "https:" not in flat and "*" not in flat.replace(
        "127.0.0.1:*", "")
    # CSP must precede the stylesheet/script it governs
    assert html.index("Content-Security-Policy") < \
        html.index('rel="stylesheet"')


def test_installer_csp_names_its_inline_script():
    html = read("desktop", "renderer", "installer.html")
    d = _csp(html)
    # inline installer script/style: unsafe-inline is required and
    # named, but still no external/eval source
    assert d["script-src"] == ["'self'", "'unsafe-inline'"]
    assert d["object-src"] == ["'none'"]
    flat = " ".join(v for vals in d.values() for v in vals)
    assert "unsafe-eval" not in flat and "https:" not in flat
    assert html.index("Content-Security-Policy") < \
        html.index('rel="stylesheet"')


def test_version_pins():
    assert read("VERSION").strip() == "0.300.0"
    assert '__version__ = "0.300.0"' in read("amvfx", "__init__.py")
    assert '"version": "0.300.0"' in read("desktop", "package.json")
    assert "## v0.295.0" in read("CHANGELOG.md")
