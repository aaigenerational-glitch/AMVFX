"""v0.234.0: CEP batch queue + relight revert snapshots (#11).

CEP: Generate was one clip and a click while busy was rejected.
Now sources queue (add current / multi-pick files), each job
snapshots its settings, per-job queued/running/done/failed/
cancelled status shows, Cancel current kills the running job,
failures never stop the queue, and a summary lands at the end.

Relight: re-rendering destroyed the previous look. The engine
now snapshots previous relit output + relight_settings.json into
relight_snapshots/v<N>/ before publish overwrites them;
revert_relight (CLI --revert, CEP Revert button) restores it,
snapshotting the current look first so revert-again redoes.
"""
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from amvfx import cli, io_utils, relight

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "AE", "cep-extension", "client", "main.js")
HTML = os.path.join(ROOT, "AE", "cep-extension", "client",
                    "index.html")
HOST = os.path.join(ROOT, "AE", "cep-extension", "host",
                    "AMVFX_Host.jsx")
JS = open(MAIN, encoding="utf-8").read()


def _job(tmp_path, frames=2):
    job = tmp_path / "job"
    for i in range(frames):
        io_utils.save_png(str(job / "source" / f"frame_{i:04d}.png"),
                          np.full((16, 16, 3), 0.2, np.float32))
        io_utils.save_png(str(job / "depth" / f"frame_{i:04d}.png"),
                          np.full((16, 16, 3), 0.5, np.float32))
    (job / "manifest.json").write_text(
        json.dumps({"fps": 24, "frames": frames}))
    return job


def _frames(job):
    return sorted(p.name for p in (job / "relit").glob("frame_*"))


# ---- relight snapshots / revert (engine) ------------------------

def test_first_render_no_snapshot_second_snapshots_previous(tmp_path):
    job = _job(tmp_path)
    first = relight.relight_job(str(job), preset="moonlight")
    assert first["previous_snapshot"] is None
    assert relight.list_relight_snapshots(str(job)) == []
    before = {n: (job / "relit" / n).read_bytes()
              for n in _frames(job)}
    settings_before = (job / "relight_settings.json").read_bytes()
    (job / "relit" / "notes.txt").write_text("mine")

    second = relight.relight_job(str(job), preset="sunset")
    snap = second["previous_snapshot"]
    assert snap["version"] == 1 and snap["frames"] == 2
    snap_dir = job / "relight_snapshots" / "v1"
    assert {n: (snap_dir / "relit" / n).read_bytes()
            for n in before} == before
    assert (snap_dir / "relight_settings.json").read_bytes() == \
        settings_before
    assert json.loads((snap_dir / "snapshot.json").read_text())[
        "version"] == 1
    # User notes in relit/ are not output: not snapshotted, kept.
    assert not (snap_dir / "relit" / "notes.txt").exists()
    assert (job / "relit" / "notes.txt").read_text() == "mine"
    # The new look really replaced the old one.
    assert (job / "relit" / "frame_0000.png").read_bytes() != \
        before["frame_0000.png"]


def test_revert_restores_and_revert_again_redoes(tmp_path):
    job = _job(tmp_path)
    relight.relight_job(str(job), preset="moonlight")
    look_a = (job / "relit" / "frame_0000.png").read_bytes()
    settings_a = (job / "relight_settings.json").read_bytes()
    relight.relight_job(str(job), preset="sunset")
    look_b = (job / "relit" / "frame_0000.png").read_bytes()

    rec = relight.revert_relight(str(job))
    assert rec["reverted_to_version"] == 1
    assert rec["replaced_snapshot"]["version"] == 2
    assert (job / "relit" / "frame_0000.png").read_bytes() == look_a
    assert (job / "relight_settings.json").read_bytes() == settings_a

    rec2 = relight.revert_relight(str(job))
    assert rec2["reverted_to_version"] == 2
    assert (job / "relit" / "frame_0000.png").read_bytes() == look_b


def test_revert_across_output_modes(tmp_path):
    job = _job(tmp_path)
    relight.relight_job(str(job))                       # sequence
    relight.relight_job(str(job), output_mode="video")  # snapshots seq
    assert (job / "relit.mp4").exists()
    assert not _frames(job)
    rec = relight.revert_relight(str(job))
    assert rec["output_mode"] == "sequence"
    assert _frames(job) == ["frame_0000.png", "frame_0001.png"]
    assert not (job / "relit.mp4").exists()
    saved = json.loads((job / "relight_settings.json").read_text())
    assert saved["output_mode"] == "sequence"


def test_revert_without_snapshot_and_bad_version(tmp_path):
    job = _job(tmp_path)
    with pytest.raises(RuntimeError, match="no relight snapshot"):
        relight.revert_relight(str(job))
    with pytest.raises(ValueError, match="positive integer"):
        relight.revert_relight(str(job), version=0)
    with pytest.raises(ValueError, match="positive integer"):
        relight.revert_relight(str(job), version=True)


def test_legacy_output_without_settings_reverts_clean(tmp_path):
    job = _job(tmp_path)
    (job / "relit").mkdir()
    (job / "relit" / "frame_0000.png").write_bytes(b"legacy frame")
    snap = relight.snapshot_previous_relight(str(job))
    assert snap["has_settings"] is False
    (job / "relit" / "frame_0000.png").write_bytes(b"newer frame")
    (job / "relight_settings.json").write_text("{}")
    relight.revert_relight(str(job))
    assert (job / "relit" / "frame_0000.png").read_bytes() == \
        b"legacy frame"
    # The legacy state had no settings record; revert restores that.
    assert not (job / "relight_settings.json").exists()


def test_snapshot_pruning_keeps_newest(tmp_path):
    job = _job(tmp_path)
    (job / "relit").mkdir()
    for i in range(4):
        (job / "relit" / "frame_0000.png").write_bytes(
            f"look {i}".encode())
        relight.snapshot_previous_relight(str(job), keep=2)
    versions = [s["version"] for s in
                relight.list_relight_snapshots(str(job))]
    assert versions == [3, 4]


def test_snapshot_symlink_root_refused(tmp_path):
    job = _job(tmp_path)
    (job / "relit").mkdir()
    (job / "relit" / "frame_0000.png").write_bytes(b"x")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    os.symlink(elsewhere, job / "relight_snapshots")
    with pytest.raises(RuntimeError, match="symlink"):
        relight.snapshot_previous_relight(str(job))
    assert relight.list_relight_snapshots(str(job)) == []


def test_cancelled_render_snapshots_nothing(tmp_path):
    import threading
    from amvfx.pipeline import CancelledError
    job = _job(tmp_path, frames=3)
    relight.relight_job(str(job))
    event = threading.Event()
    with pytest.raises(CancelledError):
        relight.relight_job(str(job), cancel_event=event,
                            progress=lambda *_: event.set())
    assert relight.list_relight_snapshots(str(job)) == []


def test_relight_cli_revert_and_list(tmp_path, capsys):
    job = _job(tmp_path)
    assert cli.relight_main([str(job), "--list-snapshots"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert cli.relight_main([str(job), "--revert"]) == 1
    assert "no relight snapshot" in capsys.readouterr().err
    relight.relight_job(str(job), preset="moonlight")
    relight.relight_job(str(job), preset="sunset")
    assert cli.relight_main([str(job), "--list-snapshots"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [s["version"] for s in listed] == [1]
    assert cli.relight_main(
        [str(job), "--revert", "--snapshot-version", "1"]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["reverted_to_version"] == 1


# ---- CEP batch queue + revert wiring (static / node) ------------

def test_cep_html_has_queue_and_revert_controls():
    html = open(HTML, encoding="utf-8").read()
    for el in ("queueAddCurrent", "queueAddFiles", "queueList",
               "queueSummary", "queueCancel", "queueClear",
               "relRevert"):
        assert f'id="{el}"' in html, el


def test_cep_queue_logic_static():
    # Per-job statuses, continue-on-failure, cancel, summary.
    for token in ('"queued"', '"running"', '"done"', '"failed"',
                  '"cancelled"', "pumpQueue", "cancelEngine",
                  "queueSummaryText", "Batch queue finished",
                  "continuing with the rest of the queue",
                  "amvfxPickFiles", "enqueueSource",
                  "queueHasActive"):
        assert token in JS, token
    # Settings snapshot at add time, not read at run time.
    assert "profile: $(\"profile\").value" in JS
    assert "passes: job.passes" not in JS  # args use job.passes.join
    assert "job.passes.join" in JS
    # Generate enqueues instead of busy-rejecting.
    gen = JS[JS.index('$("gen").addEventListener'):]
    gen = gen[:gen.index("renderQueue();")]
    assert "enqueueSource" in gen and "pumpQueue" in gen


def test_cep_revert_wiring_static():
    assert '"--revert"' in JS
    assert "relightSnapshotVersions" in JS
    assert "refreshRevertButton" in JS
    host = open(HOST, encoding="utf-8").read()
    assert "function amvfxPickFiles" in host
    assert "true)" in host  # multi-select openDialog


@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_cep_main_js_parses_and_queue_helpers():
    r = subprocess.run(["node", "--check", MAIN],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    block = JS[JS.index("function queueCounts"):
               JS.index("function renderQueue")]
    script = block + """
var jobs = [{status:"done"},{status:"failed"},{status:"queued"},
            {status:"cancelled"},{status:"running"}];
console.log(JSON.stringify({
  counts: queueCounts(jobs),
  summary: queueSummaryText(jobs),
  empty: queueSummaryText([])}));
"""
    r = subprocess.run(["node", "-e", script], capture_output=True,
                       text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["counts"] == {"queued": 1, "running": 1, "done": 1,
                             "failed": 1, "cancelled": 1, "total": 5}
    assert "1 done" in out["summary"] and "of 5" in out["summary"]
    assert out["empty"] == "Queue is empty."
