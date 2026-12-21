"""Desktop Generate stale-result truth.

Regressions: clearing the input or typing an unsupported type left
the previous clip playing under the new path (previewChosenClip
returned silently); a still image preview never updated the status,
so "Done: <old job>" stayed up; changing the input after a generate
left the old job's preset thumbnails on screen, where they read as
previews of the new clip; a failed generate kept those thumbnails;
the Generate button stayed enabled while running; a generate that
finished after the input changed painted its previews/job over the
new input; and a stale <video> error from the previous clip could
overwrite the status of the image now shown. BMP stills (accepted
by the backend) never previewed at all.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
GEN = JS[JS.index('$("gen-run").addEventListener'):
         JS.index("// ---- relight ----")]
PREVIEW = JS[JS.index("function previewChosenClip"):
             JS.index("// Player keyboard shortcuts")]


def test_empty_or_unsupported_input_clears_previous_clip():
    assert "genPlayer.clear()" in PREVIEW
    assert "unsupported" in PREVIEW
    # empty input is handled, not an early silent return
    assert "if (!path) return;" not in PREVIEW


def test_image_preview_names_itself_and_bmp_previews():
    assert "bmp" in PREVIEW
    # both branches set a Previewing status naming the file
    assert PREVIEW.count("Previewing ") >= 1
    assert "genPreviewPath" in PREVIEW


def test_input_change_invalidates_previous_job_previews():
    assert "function invalidateGenerateResult" in JS
    assert '$("gen-previews").innerHTML = ""' in JS
    assert "invalidateGenerateResult(path)" in PREVIEW
    assert "genResultInput" in JS


def test_generate_busy_error_and_snapshot_truth():
    assert '$("gen-run").disabled = true' in GEN
    assert '$("gen-run").disabled = false' in GEN
    # snapshot taken at click; body posts the snapshot, not live field
    assert "const input = " in GEN
    assert "generatePayload(input)" in GEN
    assert "input: input," in JS  # in shared generatePayload
    # empty input refused before a job starts
    assert "pick an image or video" in GEN
    # finished-after-input-change: history kept, previews not painted
    assert "input changed while generating" in GEN
    assert GEN.index("input changed while generating") < \
        GEN.index("renderThumbs($(\"gen-previews\")")
    # error path clears the old thumbnails
    catch = GEN[GEN.index("} catch (e)"):]
    assert '$("gen-previews").innerHTML = ""' in catch


def test_stale_video_error_cannot_overwrite_current_status():
    err = PREVIEW[PREVIEW.index('genPlayer.video.addEventListener("error"'):]
    assert "genPlayer.mode" in err
    assert "genPreviewPath" in err
