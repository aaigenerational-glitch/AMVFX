"""Generate job history/library truth (v0.131.0).

Desktop generate never recorded history (only Gradio did), concurrent
records shared one tmp file and lost jobs, and malformed manifest
fields could raise out of the best-effort recorder.
Run: python -m pytest tests/test_generate_history_library.py
"""
import json
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from amvfx import desktop_api, history  # noqa: E402


def test_concurrent_records_lose_nothing(tmp_path):
    path = str(tmp_path / "history.json")
    threads = [threading.Thread(
        target=history.record_job,
        args=(f"clip{i}.mp4", "lite", ["alpha"], str(tmp_path / f"o{i}"),
              3, (64, 64)),
        kwargs={"path": path}) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    loaded = history.load_history(path)
    assert len(loaded) == 12
    assert {e["input"] for e in loaded} == {
        f"clip{i}.mp4" for i in range(12)}
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]


def test_malformed_fields_degrade_never_raise(tmp_path):
    path = str(tmp_path / "history.json")
    e = history.record_job("a.mp4", "lite", "alpha", "/tmp/x",
                           "junk", None, path=path,
                           output_mode="video", resumed=True)
    assert e["passes"] == ["alpha"]  # not ['a', 'l', 'p', 'h', 'a']
    assert e["frames"] == 0 and e["resolution"] == ""
    assert e["output_mode"] == "video" and e["resumed"] is True
    e2 = history.record_job(None, None, None, None, True, ("x",),
                            path=path)
    assert e2 is not None and e2["frames"] == 0
    md = history.format_history(history.load_history(path))
    assert "video (reused)" in md


def test_annotate_and_cap(tmp_path):
    job = tmp_path / "job_amvfx"
    (job / "source").mkdir(parents=True)
    (job / "source" / "frame_0000.png").write_bytes(b"x")
    (job / "manifest.json").write_text(
        json.dumps({"passes": ["source"], "frames": 1}))
    bare = tmp_path / "bare"
    bare.mkdir()
    rows = history.annotate_history([
        {"output": str(job)}, {"output": str(bare)},
        {"output": str(tmp_path / "gone")}, {"output": 42}, "junk"])
    assert [r["available"] for r in rows] == [True, False, False, False]
    assert rows[1]["output_exists"] and not rows[1]["manifest_exists"]
    path = tmp_path / "history.json"
    path.write_text(json.dumps(
        [{"input": f"j{i}.mp4"} for i in range(50)]))
    loaded = history.load_history(str(path))
    assert len(loaded) == history.MAX_ENTRIES
    assert loaded[0]["input"] == "j49.mp4"


