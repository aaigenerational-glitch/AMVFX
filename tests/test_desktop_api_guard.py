"""Desktop sidecar request guard (v0.136.0).

Binding 127.0.0.1 was the only protection on an API that can generate
(writes files), apply updates, remove models and serve local media via
/file. Any local process, or a website that found the ephemeral port
(simple cross-origin POSTs, DNS rebinding), could drive it. The shell
now mints a per-launch token; Host/Origin checks run regardless.
"""
import http.client
import json
import os
import threading
from http.server import ThreadingHTTPServer

import pytest

from amvfx import desktop_api

TOKEN = "test-token-0123456789abcdef"


@pytest.fixture()
def token(monkeypatch):
    monkeypatch.setenv("AMVFX_API_TOKEN", TOKEN)
    return TOKEN


def reject(headers, query=None, allow_query_token=False):
    return desktop_api.request_rejection(
        headers, query, allow_query_token=allow_query_token)


def test_no_token_configured_still_blocks_websites(monkeypatch):
    monkeypatch.delenv("AMVFX_API_TOKEN", raising=False)
    # Shell IPC request: local Host, no Origin -> allowed.
    assert reject({"Host": "127.0.0.1:51234"}) is None
    # Trusted file:// renderer media load.
    assert reject({"Host": "127.0.0.1:51234", "Origin": "null"}) is None
    assert reject({"Host": "localhost:51234",
                   "Origin": "file://"}) is None
    # DNS rebinding: attacker hostname resolving to 127.0.0.1.
    assert "not local" in reject({"Host": "evil.example:51234"})
    # CSRF / simple cross-origin POST from a real website.
    assert "cross-origin" in reject(
        {"Host": "127.0.0.1:51234", "Origin": "https://evil.example"})
    assert "cross-origin" in reject(
        {"Host": "127.0.0.1:51234", "Origin": "http://127.0.0.1.evil.example"})


def test_token_required_and_compared(token):
    base = {"Host": "127.0.0.1:51234"}
    assert "session token" in reject(base)
    assert "session token" in reject({**base, "X-AMVFX-Token": "wrong"})
    assert "session token" in reject({**base, "X-AMVFX-Token": ""})
    assert reject({**base, "X-AMVFX-Token": TOKEN}) is None
    # Header names are case-insensitive on the wire.
    assert reject({**base, "x-amvfx-token": TOKEN}) is None
    # Even a correct token does not save a cross-origin website.
    assert "cross-origin" in reject(
        {**base, "X-AMVFX-Token": TOKEN,
         "Origin": "https://evil.example"})


def test_query_token_only_for_file(token):
    base = {"Host": "127.0.0.1:51234", "Origin": "null"}
    query = {"path": ["/tmp/x.png"], "token": [TOKEN]}
    assert reject(base, query, allow_query_token=True) is None
    # API routes must use the header, keeping tokens out of API URLs.
    assert "session token" in reject(base, query,
                                     allow_query_token=False)
    assert "session token" in reject(
        base, {"token": ["wrong"]}, allow_query_token=True)


@pytest.fixture()
def live_server(token):
    server = ThreadingHTTPServer(("127.0.0.1", 0), desktop_api.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def call(port, method, path, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request(method, path, body=body,
                 headers={"Connection": "close", **(headers or {})})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    return resp.status, data


def test_live_server_enforces_guard(live_server, tmp_path):
    port = live_server
    # No token: status, a state-changing POST and /file all refused
    # before routing (update/apply must never run unauthenticated).
    assert call(port, "GET", "/api/status")[0] == 403
    assert call(port, "POST", "/api/update/apply", body="{}")[0] == 403
    img = tmp_path / "frame.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    assert call(port, "GET", f"/file?path={img}")[0] == 403
    # Wrong token and website Origin are refused too.
    assert call(port, "GET", "/api/status",
                {"X-AMVFX-Token": "nope"})[0] == 403
    assert call(port, "GET", "/api/status",
                {"X-AMVFX-Token": TOKEN,
                 "Origin": "https://evil.example"})[0] == 403
    # Shell-style request works and reports the security posture
    # without leaking the token.
    status, data = call(port, "GET", "/api/status",
                        {"X-AMVFX-Token": TOKEN})
    assert status == 200
    payload = json.loads(data)
    assert payload["api_security"] == {
        "bind": "127.0.0.1", "token_required": True,
        "host_origin_guard": True}
    assert TOKEN.encode() not in data
    # Renderer media load: query token on /file, HEAD included.
    assert call(port, "GET",
                f"/file?path={img}&token={TOKEN}")[0] == 200
    assert call(port, "HEAD",
                f"/file?path={img}&token={TOKEN}")[0] == 200
    assert call(port, "HEAD", f"/file?path={img}")[0] == 403
    # Query token does not unlock API routes.
    assert call(port, "GET", f"/api/status?token={TOKEN}")[0] == 403


def test_shell_and_renderer_wiring():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    main = open(os.path.join(root, "desktop", "main.js")).read()
    preload = open(os.path.join(root, "desktop", "preload.js")).read()
    app = open(os.path.join(
        root, "desktop", "renderer", "app.js")).read()
    # Shell mints a random per-launch token, hands it to the sidecar
    # via env and to every IPC-proxied request via header.
    assert "crypto.randomBytes(32)" in main
    assert "AMVFX_API_TOKEN: apiToken" in main
    assert '"X-AMVFX-Token": apiToken' in main
    assert 'ipcMain.handle("api-token"' in main
    assert "apiToken" in preload
    # Renderer media URLs carry the token; it is the only /file site.
    assert app.count("/file?path=") == 1
    assert "token=${encodeURIComponent(apiToken)}" in app
