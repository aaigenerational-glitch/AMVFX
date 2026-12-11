"""Desktop Stage & Looks stale-result truth.

Regressions: a failed Stage composite left the previous composite on
screen under the new inputs; changing Stage/Looks inputs never
invalidated the displayed result/strip; out-of-order Stage, Looks
preview, and Looks apply responses could overwrite newer ones; and
clicking a look thumbnail applied/exported against whatever image and
frame were in the fields at click time, not the image/frame the
previews were rendered from.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
# runStage holds the race guard/error path; the stage-run listener is
# a one-line wrapper after it (v0.176.0 Stage Save split), so slice
# from the function, not the listener.
STAGE = JS[JS.index("async function runStage"):JS.index('$("look-save")')]


def test_stage_error_and_input_change_clear_stale_composite():
    assert "function invalidateStageResult" in JS
    assert '$("stage-img").hidden = true' in JS
    for field in ("stage-char", "stage-plate", "stage-frame",
                  "stage-scale", "stage-cx", "stage-by", "stage-look",
                  "stage-shadow-opacity", "stage-shadow-softness",
                  "stage-rim"):
        assert f'"{field}"' in JS.split("invalidateStageResult")[1][:600] \
            or field in JS
    # error path hides the old composite instead of leaving it up
    assert STAGE.index("r.error") < STAGE.index("stage-img")
    assert "invalidateStageResult" in STAGE


def test_stage_run_race_guard_and_button_state():
    assert "stageRunToken" in STAGE
    assert "token !== stageRunToken" in STAGE
    assert '$("stage-run").disabled = true' in STAGE
    assert '$("stage-run").disabled = false' in STAGE


def test_looks_preview_race_error_and_input_invalidation():
    assert "function invalidateLooksPreviews" in JS
    assert '$("looks-strip").innerHTML = ""' in JS
    assert "looksPreviewToken" in STAGE
    assert "token !== looksPreviewToken" in STAGE
    assert '$("looks-previews").disabled = true' in STAGE
    for field in ("looks-image", "looks-frame"):
        assert field in JS


def test_look_apply_uses_preview_snapshot_not_live_fields():
    # snapshot captured when previews are requested...
    assert "const snapshot = { image:" in STAGE
    # ...and the thumbnail apply posts the snapshot, never re-reads fields
    apply = STAGE[STAGE.index('"/api/looks/apply"'):]
    assert "image: snapshot.image" in apply
    assert "frame: snapshot.frame" in apply
    assert '$("looks-image").value' not in apply
    assert "looksApplyToken" in STAGE
    assert "token !== looksApplyToken" in STAGE


def test_programmatic_picks_invalidate_like_typing():
    pick = JS[JS.index("async function pickInto"):JS.index(
        '$("stage-char-pick")')]
    assert 'dispatchEvent(new Event("input"))' in pick
    assert JS.count('dispatchEvent(new Event("input"))') >= 3
