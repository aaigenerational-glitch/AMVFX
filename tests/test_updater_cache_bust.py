"""Updater must never read a CDN-cached VERSION (John 2026-12-20:
v0.248 installed, v0.258 pushed, app said up to date because
raw.githubusercontent.com serves Cache-Control: max-age=300)."""
import json
import urllib.request

from amvfx import updater


def _capture(monkeypatch, body=b"0.999.0\n"):
    urls = []

    def fake_fetch(url):
        urls.append(url)
        return body

    monkeypatch.setattr(updater, "_fetch", fake_fetch)
    return urls


def test_remote_version_cache_busts_unique(monkeypatch):
    urls = _capture(monkeypatch)
    assert updater.remote_version() == "0.999.0"
    assert updater.remote_version() == "0.999.0"
    assert len(urls) == 2
    for u in urls:
        assert u.startswith(updater.VERSION_URL + "?_amvfx_cb=")
    assert urls[0] != urls[1]  # unique per check


def test_recent_commits_cache_busts(monkeypatch):
    urls = _capture(monkeypatch, json.dumps([]).encode())
    assert updater.recent_commits(3) == []
    assert "_amvfx_cb=" in urls[0]
    assert "per_page=3" in urls[0]


def test_fetch_sends_no_cache_headers(monkeypatch):
    seen = {}

    class Resp:
        def read(self):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["headers"] = {k.lower(): v for k, v in req.header_items()}
        return Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert updater._fetch("https://example.invalid/VERSION") == b"ok"
    assert seen["headers"]["cache-control"] == "no-cache"
    assert seen["headers"]["pragma"] == "no-cache"


def test_bust_preserves_existing_query():
    assert updater._bust("https://x/y?a=1").startswith(
        "https://x/y?a=1&_amvfx_cb=")
    assert updater._bust("https://x/y").startswith(
        "https://x/y?_amvfx_cb=")


def test_zipball_and_models_fetch_busted():
    src = open(updater.__file__, encoding="utf-8").read()
    assert "_bust(ZIPBALL_URL)" in src
    assert '"/models.json")).decode' in src  # models.json bust-wrapped
