"""Unified Workspace Phase 2 (v0.308.0): Generate + Relight modes.

Generate splits rails (source+passes left, inspector right, primary
in top bar, progress in timeline status). Relight: looks left,
inspector right, rig chain as timeline lane group, light handles
overlay programme preview, scopes collapsed dock, hold-before
reachable. Centre children invariant + preview area gates remain.
"""
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _read(*parts):
    with open(os.path.join(ROOT, *parts)) as fh:
        return fh.read()


HTML = _read("desktop", "renderer", "index.html")
JS = _read("desktop", "renderer", "app.js")
CSS = _read("desktop", "renderer", "styles.css")


def test_generate_mode_rail_split():
    assert 'data-ws-left="generate"' in HTML
    assert 'id="ws-gen-run"' in HTML  # primary in top bar
    assert 'id="ws-gen-status"' in HTML  # progress in timeline
    assert "function initWorkspacePhase2" in JS
    assert 'genLeft.appendChild(srcRow)' in JS
    assert 'genLeft.appendChild(passes)' in JS
    assert 'status.appendChild(progress)' in JS
    # Internal generate player never competes with programme preview
    assert ".ws-mode-panel #gen-player{display:none!important}" in CSS


def test_relight_mode_rail_split_rig_lanes():
    assert 'data-ws-left="relight"' in HTML
    assert 'id="ws-rig-lanes"' in HTML
    assert "relLeft.appendChild(looks)" in JS
    assert "lanes.appendChild(rig)" in JS
    # Rig lanes only in Relight; timeline lanes never evicted
    assert 'rig.hidden = mode !== "relight"' in JS
    assert "#ws-rig-lanes .rig-chain-strip" in CSS


def test_light_handles_overlay_programme_preview():
    assert "preview.appendChild(lightHandle)" in JS
    assert "#ws-preview .light-handle{position:absolute" in CSS
    # Drag math reads programme preview rect, not hidden stage
    assert 'host.contains(lightHandle)' in JS
    assert 'el.hidden = mode !== "relight"' in JS


def test_hold_before_and_scopes_reachable():
    assert "tools.insertBefore(hold, tools.firstChild)" in JS
    assert 'dock.className = "ws-scopes-dock"' in JS
    assert "dock.appendChild(scopes)" in JS  # collapsed <details>


def test_centre_invariant_and_preview_freshness():
    centre = HTML[HTML.index('id="ws-centre"'):]
    centre = centre[:centre.index('id="ws-right"')]
    assert 'id="ws-preview"' in centre
    assert 'id="ws-transport"' in centre
    for junk in ("history", "gallery", "snapshot", "scopes",
                 "rig", "looks"):
        assert junk not in centre.lower()
    # Preset renders mirror into programme preview immediately
    assert "MutationObserver" in JS
    assert 'relight: ["rel-overlay", "rel-frame"]' in JS


def test_version_bumped():
    assert _read("VERSION").strip() == "0.308.0"
