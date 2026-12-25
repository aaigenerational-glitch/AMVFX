"""v0.317.2 QoL audit: shortcuts overlay, chain+timeline
undo/redo, toasts, recent media, drag-drop everywhere (.cube),
empty states with next actions."""
import os

from amvfx import settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def test_recent_media_validation():
    out = settings.validate_settings({"recent_media": [
        {"path": "/a.mp4", "kind": "clip", "at": 5},
        {"path": "/a.mp4", "kind": "clip"},
        {"path": 123, "kind": "clip"},
        {"path": "/job", "kind": "job", "at": "x"},
        {"path": "/b", "kind": "nope"},
        "junk"]})
    assert out["recent_media"] == [
        {"path": "/a.mp4", "kind": "clip", "at": 5},
        {"path": "/job", "kind": "job", "at": 0}]
    many = [{"path": f"/f{i}.mp4", "kind": "clip"}
            for i in range(20)]
    out = settings.validate_settings({"recent_media": many})
    assert len(out["recent_media"]) == 12
    out = settings.validate_settings({"recent_media": "nope"})
    assert out["recent_media"] == []


def test_qol_renderer_wiring():
    app = read("desktop", "renderer", "app.js")
    for marker in ("function toast(", "toast-root",
                   "SHORTCUTS", "renderShortcuts",
                   "undoChain", "redoChain", "undoTimeline",
                   "redoTimeline", "pushTimelineUndo",
                   "rememberRecent", "recentMediaHtml",
                   "open-recent", "drop-hint",
                   "Drop a clip / job folder to open",
                   "Bin is empty — import media",
                   "Nothing recent yet"):
        assert marker in app, marker
    # Ctrl+Z routes by section; redo both spellings.
    assert 'S.section === "timeline") undoTimeline()' in app
    assert 'e.key.toLowerCase() === "y"' in app
    css = read("desktop", "renderer", "styles.css")
    for marker in ("#toast-root", ".toast.error", "#drop-hint",
                   ".shortcuts-card"):
        assert marker in css, marker
    assert read("VERSION").strip() == "0.317.2"
