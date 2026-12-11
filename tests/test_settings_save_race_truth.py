"""Desktop settings-save race truth (Generate + Relight OM).

Regressions: the engine is a ThreadingHTTPServer and
update_settings() was an unlocked read-modify-write, so two
overlapping patches (a Generate output-module change and a Relight
one, or a generate job persisting its settings while the user
changed a control) could each merge over the same stale base and
the later write silently lost the earlier patch.  In the desktop,
saveSettings() had no ordering either: overlapping saves raced and
the slower OLDER response ran applySettings() last, reverting the
newer control the user had just set.
"""
import os
import threading
import time

from amvfx import settings as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def test_concurrent_patches_do_not_lose_each_other(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path))
    real_write = S._atomic_write_json

    def slow_write(path, data):
        time.sleep(0.05)  # widen the read-modify-write window
        return real_write(path, data)

    monkeypatch.setattr(S, "_atomic_write_json", slow_write)
    patches = [{"video_crf": 20}, {"relight_video_crf": 22},
               {"max_width": 1280}, {"device": "cpu"}]
    threads = [threading.Thread(target=S.update_settings, args=(p,))
               for p in patches]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    out = S.load_settings()
    assert out["video_crf"] == 20
    assert out["relight_video_crf"] == 22
    assert out["max_width"] == 1280
    assert out["device"] == "cpu"


def test_desktop_saves_are_serialised_and_stale_replies_dropped():
    assert "let settingsSaveSeq = 0;" in JS
    assert "let settingsSaveChain = Promise.resolve();" in JS
    fn = JS[JS.index("function saveSettings"):]
    fn = fn[:fn.index("\n}\n")]
    # queued in the order the user made them, chain survives errors
    assert "settingsSaveChain.then" in fn
    assert "settingsSaveChain = run.catch(() => {});" in fn
    # only the newest save paints its settings over the controls
    assert "if (seq === settingsSaveSeq)" in fn
