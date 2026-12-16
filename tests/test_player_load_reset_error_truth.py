"""Desktop player load-reset + decode-error truth.

Regressions: loadVideo() never paused the previous clip (only the
button said paused), never reset frame/seek/readout, and removing
src without load() does not unload it — so the old clip kept
playing under the new name until the new metadata arrived, and
live relight rendered the PREVIOUS clip's frame (relPlayer.frame
was stale) over the new clip at frame 0. A clip the browser
cannot decode sat as a silent black player under a
"Previewing/Loaded" status: no error listener existed.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _helpers_js():
    start = JS.index("function mediaErrorMessage")
    end = JS.index("class Player")
    return JS[start:end]


@pytest.mark.skipif(not shutil.which("node"), reason="node not available")
def test_media_error_messages_name_the_fix():
    script = _helpers_js() + """
const out = [1, 2, 3, 4, 0, null, "x"].map(
  (c) => mediaErrorMessage(c));
console.log(JSON.stringify(out));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    aborted, network, decode, unsupported, zero, nul, junk = \
        json.loads(r.stdout)
    assert aborted == ""  # new pick interrupting fetch: silent
    assert "engine is running" in network
    assert "corrupt" in decode
    assert "codec" in unsupported and "MP4 (H.264)" in unsupported
    for msg in (zero, nul, junk):
        assert "MP4 (H.264)" in msg


def test_load_video_resets_state_before_await():
    body = JS[JS.index("async loadVideo"):JS.index("clear() {")]
    reset = body.index("this.frame = 0; this.scrubbing = false;")
    assert reset < body.index("await fileUrl(path)")
    assert "this.video.pause();" in body
    assert 'this.video.removeAttribute("src");' in body
    assert "this.video.load();" in body  # removing src alone
    # does not unload the old clip (HTML spec)
    assert "this.resetReadout();" in body


def test_clear_unloads_and_sequence_ends_stale_scrub():
    clear = JS[JS.index("clear() {"):JS.index("async loadSequence")]
    assert "this.video.load();" in clear
    assert "this.resetReadout();" in clear
    seq = JS[JS.index("async loadSequence"):JS.index("async showFrame")]
    assert "this.scrubbing = false;" in seq


def test_error_listener_ignores_unload_and_names_failure():
    assert 'this.video.addEventListener("error"' in JS
    assert '!this.video.getAttribute("src")' in JS
    assert "mediaErrorMessage(" in JS
    assert "status.textContent = msg;" in JS
