"""Generate preflight probe must stay truthful after the pick.

Regressions: the probe ran only when a clip was picked, so changing
trim, max width, profile/device or any Output Module control left a
stale "preflight OK" (old trimmed estimate, old output folder) on
screen for a request Generate would run differently; and the probe
read trim/max-width with bare Number(), so a cleared field probed
as 0 ("whole clip / source width") and painted OK for a request
Generate itself refuses. CRF/Export FPS were likewise never part
of the readiness the status line claimed.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def test_probe_validates_range_crf_fps_before_calling_api():
    probe = JS.split("async function probeGenerateInput", 1)[1]
    probe = probe.split("\n}\n", 1)[0]
    # same validators Generate's Run handler uses, before the API call
    assert "readGenerateRange()" in probe
    assert "isWholeCrf(" in probe
    assert probe.index("readGenerateRange()") < probe.index('"/api/preflight"')
    # validated values go to the API, never bare Number(field)
    assert "start_frame: range.start" in probe
    assert "end_frame: range.end" in probe
    assert "max_width: range.maxWidth" in probe
    assert 'Number($("gen-start").value)' not in probe
    assert 'Number($("gen-max-width").value)' not in probe


def test_control_changes_reprobe_current_input():
    assert "scheduleGenerateReprobe" in JS
    for control in ("gen-profile", "gen-device", "gen-output-mode",
                    "gen-exr-companion", "gen-imgfmt", "gen-container",
                    "gen-codec", "gen-crf", "gen-fps", "gen-max-width",
                    "gen-collision", "gen-start", "gen-end"):
        assert f'"{control}"' in JS.split("scheduleGenerateReprobe", 1)[1]
    # only for a previewed input, never over a running generate
    reprobe = JS.split("function scheduleGenerateReprobe", 1)[1]
    reprobe = reprobe.split("\n}\n", 1)[0]
    assert "genPreviewPath" in reprobe
    assert '$("gen-run").disabled' in reprobe
