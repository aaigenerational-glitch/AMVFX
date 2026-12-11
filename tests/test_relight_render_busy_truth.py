"""Desktop Anime Relight render/preview busy + stale-result truth.

Regressions: Render / Save preset / preset previews / preset
thumbnails shared one progress bar with no busy guard, so a second
click hit runJob's "already running" throw and painted it as an
Error over the job still running; neither render nor preset
previews checked the job field on completion, so switching jobs
mid-render painted the old job's result image and preset thumbnails
over the new clip; loading a new job left the previous job's result
and thumbnails on screen; and live-relight failures were swallowed
whole, so a job with missing passes simply never previewed.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _fn(name, end):
    return JS.split(name)[1].split(end)[0]


def test_busy_guard_disables_all_relight_job_buttons():
    body = _fn("function setRelJobBusy", "function relJobBusyNote")
    for btn in ("rel-render", "rel-save-custom", "rel-previews-btn"):
        assert btn in body
    assert "#rel-previews button" in body
    assert "b.disabled = busy" in body


def test_render_and_previews_refuse_while_busy_and_without_job():
    previews = _fn("async function loadPresetPreviews",
                   '$("rel-previews-btn")')
    render = _fn("async function renderRelight", '$("rel-render")')
    for body in (previews, render):
        assert "if (relJobBusy)" in body
        assert "pick a generated AMVFX job folder first" in body
        assert "setRelJobBusy(true)" in body
        assert "setRelJobBusy(false)" in body  # finally: never wedged


def test_render_snapshots_job_and_drops_stale_result():
    render = _fn("async function renderRelight", '$("rel-render")')
    assert 'const job = $("rel-job").value.trim()' in render
    assert "job_dir: job" in render
    assert '$("rel-job").value.trim() !== job' in render
    assert "result was not shown" in render
    # the result image is only painted if the job is still current
    # after the fileUrl await
    assert '$("rel-job").value.trim() === job' in render


def test_preset_previews_snapshot_job_and_drop_stale_thumbs():
    previews = _fn("async function loadPresetPreviews",
                   '$("rel-previews-btn")')
    assert "job_dir: job" in previews
    assert '$("rel-job").value.trim() !== job' in previews
    assert "they were not shown" in previews
    assert "await renderThumbs" in previews


def test_job_load_clears_previous_result_and_thumbnails():
    body = _fn("async function loadRelightSequence",
               '$("rel-job").addEventListener')
    assert '$("rel-result").hidden = true' in body
    assert '$("rel-previews").innerHTML = ""' in body


def test_live_relight_errors_surface_once_per_job():
    assert "function noteLiveRelightError" in JS
    assert "lastLiveRelightError" in JS
    live = _fn("async function liveRelight", "const relPlayer")
    assert "noteLiveRelightError(wantedJob, r.error)" in live
    assert "noteLiveRelightError(wantedJob, e.message)" in live
    assert "keep playing" not in live  # the old silent swallow
    # a success re-arms the notice
    assert 'lastLiveRelightError = ""' in live
