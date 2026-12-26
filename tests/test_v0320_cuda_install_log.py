"""v0.321.0 CUDA install log garbage + stuck-at-9/10 blindness.

John's v0.319.0 photos: log tail was 40 copies of rich redraw
"------ --- 9/10 [torch]", percent frozen 58% while unpacking.
Fixture replays captured rich output incl. repeated 9/10 lines.
"""
import pathlib, sys
import pytest
from amvfx import gpu_probe
ROOT = pathlib.Path(__file__).resolve().parents[1]

FAKE = r'''
import sys, time
mode = sys.argv[1]
if mode == "rich":
    print("Looking in indexes: https://download.pytorch.org/whl/cu126", flush=True)
    print("Collecting torch", flush=True)
    print("Collecting torch", flush=True)
    print("Downloading torch-2.9.0+cu126-cp312-win_amd64.whl (2500.0 MB)", flush=True)
    for done in (500, 1500, 2500):
        sys.stdout.write(f"\r------ --- {done}.0/2500.0 MB 45.0 MB/s eta 0:00:20")
        sys.stdout.flush(); time.sleep(0.25)
    print("\nInstalling collected packages: nvidia-cuda-runtime, torch", flush=True)
    for i in range(12):
        sys.stdout.write("\r------ --- 9/10 [torch]")
        sys.stdout.flush(); time.sleep(0.08)
    sys.stdout.write("\r------ --- 10/10 [torch]\n"); sys.stdout.flush()
    print("Successfully installed torch-2.9.0+cu126", flush=True)
elif mode == "stuck":
    print("Collecting torch", flush=True)
    print("Downloading torch-2.9.whl (100.0 MB)", flush=True)
    sys.stdout.write("\r100.0/100.0 MB 10.0 MB/s eta 0:00:00"); sys.stdout.flush()
    print("\nInstalling collected packages: torch", flush=True)
    for i in range(30):
        sys.stdout.write("\r------ --- 9/10 [torch]")
        sys.stdout.flush(); time.sleep(0.1)
    print("\nSuccessfully installed torch-2.9.0", flush=True)
'''


def _run(tmp_path, mode, **kw):
    script = tmp_path / "fakepip.py"
    script.write_text(FAKE)
    events = []
    gpu_probe._pip_install(
        [sys.executable, "-u", str(script), mode],
        progress=lambda m, f, d=None: events.append((m, f, d or {})),
        label="CUDA torch", base=0.05, span=0.60, **kw)
    return events


def test_rich_fixture_clean_log_monotonic(tmp_path):
    events = _run(tmp_path, "rich", heartbeat_s=0.3)
    fracs = [f for _m, f, _d in events]
    assert fracs == sorted(fracs)
    assert fracs[-1] == pytest.approx(0.65)
    log = events[-1][2]["log_tail"]
    joined = "\n".join(log)
    assert "9/10" not in joined and "------" not in joined
    assert log.count("Collecting torch") == 1  # deduped
    for needle in ("Looking in indexes", "Collecting torch",
                   "Downloading torch-2.9.0",
                   "Installing collected packages",
                   "Successfully installed torch"):
        assert needle in joined, needle
    msgs = " | ".join(m for m, _f, _d in events)
    assert "Downloading torch 1.50 GB/2.50 GB" in msgs
    assert "package 9/10 [torch]" in msgs
    assert "unpacking wheels" in msgs
    # percent paced by bytes first: mid-download below installing
    dl = [f for m, f, _d in events if m.startswith("Downloading")]
    inst = [f for m, f, _d in events if "package 9/10" in m]
    assert dl and inst and max(dl) < max(inst) < 0.65
    det = [d for _m, _f, d in events if d.get("pkg_count") == 10]
    assert det and det[0]["pkg_index"] == 9
    assert det[0]["pkg_current"] == "torch"
    assert det[0]["indeterminate"] is True
    assert det[0]["phase"] == "installing"
    assert "elapsed_s" in det[0]


def test_stuck_at_9_of_10_stall_guidance(tmp_path):
    events = _run(tmp_path, "stuck", heartbeat_s=0.25,
                  stall_after_s=0.9)
    stalled = [(m, d) for m, _f, d in events if d.get("stall")]
    assert stalled, [m for m, _f, _d in events]
    msg = stalled[0][0]
    assert "9/10 [torch]" in msg
    assert "no progress / no output for" in msg
    assert "waiting is safe" not in msg  # guidance wording below
    assert "give it a few minutes" in msg
    assert "Cancel then Retry" in msg
    assert "resumes from pip cache" in msg
    assert "Antivirus" in msg
    assert events[-1][1] == pytest.approx(0.65)  # not killed


def test_redraw_classifier():
    for line in ("------ --- 9/10 [torch]",
                 "━━━ 1.2/2.5 GB 45.2 MB/s eta 0:00:29",
                 " 50% |████| 50.0MB/100.0MB",
                 "------------", "9/10 [torch]"):
        assert gpu_probe._is_progress_redraw(line), line
        assert not gpu_probe._meaningful_log_line(line), line
    for line in ("Collecting torch",
                 "Downloading torch-2.9.whl (2,501.2 MB)",
                 "Installing collected packages: torch",
                 "Successfully installed torch-2.9.0",
                 "ERROR: No matching distribution found",
                 "Using cached torch-2.9.whl (100.0 MB)"):
        assert gpu_probe._meaningful_log_line(line), line


def test_parser_package_count_and_bytes():
    s = gpu_probe._PipState("CUDA torch")
    s.feed("Downloading torch-2.9.whl (2500.0 MB)")
    s.feed("2500.0/2500.0 MB 45.0 MB/s eta 0:00:00")
    dl_frac = s.fraction()
    s.feed("Installing collected packages: torch")
    s.feed("------ --- 9/10 [torch]")
    assert (s.pkg_index, s.pkg_count, s.pkg_current) == (9, 10, "torch")
    assert s.stage == "installing"
    assert dl_frac < s.fraction() < 1.0
    assert "package 9/10 [torch]" in s.message()
    assert "2.50 GB downloaded" in s.message()
    s.feed("------ --- 10/10 [torch]")
    assert s.fraction() > 0.9


def test_ui_elapsed_shimmer_pins():
    app = (ROOT / "desktop/renderer/app.js").read_text()
    for needle in ("fmtElapsed", "data-cuda-elapsed",
                   "data-progress-elapsed", "indeterminate",
                   "unpacking (bar shimmers",
                   "waiting is safe", "finished pieces stay"):
        assert needle in app, needle
    css = (ROOT / "desktop/renderer/styles.css").read_text()
    assert ".progress-fill.indeterminate" in css
    assert "amvfx-shimmer" in css
    src = (ROOT / "amvfx/gpu_probe.py").read_text()
    assert "CUDA torch installed and kept" in src
    assert "--no-cache-dir" not in src
