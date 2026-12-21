"""Audio waveform + passthrough truth (bundle 18).

AMVFX decodes picture only, so audio used to vanish with a
warning. This module is the honest middle ground:

* ``waveform_peaks`` decodes the audio track with ffmpeg (mono,
  8 kHz, s16le) and reduces it to min/max/rms buckets for the
  player + timeline waveform lanes. No ffmpeg / no audio track
  returns a named note, never a fake flat line pretending to be
  silence that was measured.
* ``mux_audio`` copies a finished silent movie + the original
  audio into one file, trying a bit-identical stream copy first
  and falling back to an AAC/Opus re-encode when the container
  refuses the source codec. The result dict names which of the
  two actually happened -- "passthrough" is only claimed when
  the stream was copied.
* ``job_audio_source`` finds the audio a job folder can honestly
  offer a render: the ``source.<container>`` movie Generate
  wrote (which carries the original audio since bundle 18).
  Sequence/EXR jobs have no movie and therefore no audio to
  carry; that is reported, not papered over.
"""
import math
import os
import subprocess
import tempfile

import numpy as np

_VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm")
# Container -> fallback audio encoder when stream copy is refused.
_FALLBACK_CODEC = {"mp4": "aac", "mov": "aac", "mkv": "aac",
                   "webm": "libopus"}


def peaks_from_samples(samples, buckets=240):
    """Min/max/rms buckets from mono float samples in [-1, 1].

    Pure + testable without ffmpeg. Empty input returns empty
    buckets (the caller names why); bucket count is clamped so a
    hostile API caller cannot ask for a megabyte of peaks.
    """
    buckets = max(8, min(2000, int(buckets)))
    a = np.asarray(samples, dtype=np.float64).ravel()
    a = np.nan_to_num(a, nan=0.0, posinf=1.0, neginf=-1.0)
    a = np.clip(a, -1.0, 1.0)
    if a.size == 0:
        return {"buckets": 0, "min": [], "max": [], "rms": [],
                "peak": 0.0}
    edges = np.linspace(0, a.size, buckets + 1).astype(int)
    mins, maxs, rmss = [], [], []
    for i in range(buckets):
        seg = a[edges[i]:max(edges[i] + 1, edges[i + 1])]
        mins.append(round(float(seg.min()), 4))
        maxs.append(round(float(seg.max()), 4))
        rmss.append(round(float(np.sqrt(np.mean(seg * seg))), 4))
    return {"buckets": buckets, "min": mins, "max": maxs,
            "rms": rmss, "peak": round(float(np.abs(a).max()), 4)}


def _ffmpeg():
    from . import ffmpeg_tools
    try:
        return ffmpeg_tools.find_ffmpeg()
    except Exception:
        return None


def waveform_peaks(path, buckets=240, max_seconds=3600.0):
    """Waveform buckets for a media file's first audio track.

    Returns {has_audio, note, duration, sample_rate, **peaks}.
    ``has_audio`` is only True when samples were actually
    decoded; a silent-but-present track decodes to zero peaks
    with has_audio True (measured silence, not a guess).
    """
    out = {"has_audio": False, "note": "", "duration": None,
           "sample_rate": 8000, "buckets": 0, "min": [], "max": [],
           "rms": [], "peak": 0.0, "path": str(path or "")}
    if not path or not os.path.isfile(str(path)):
        out["note"] = "no media file to read audio from"
        return out
    exe = _ffmpeg()
    if not exe:
        out["note"] = ("ffmpeg not available — audio waveform "
                       "cannot be measured (install ffmpeg from "
                       "the Updates tab)")
        return out
    rate = 8000
    cmd = [exe, "-v", "error", "-i", str(path), "-vn",
           "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"]
    try:
        proc = subprocess.run(
            cmd, capture_output=True,
            timeout=max(30.0, float(max_seconds) / 20.0))
    except Exception as exc:
        out["note"] = f"audio decode failed ({exc})"
        return out
    raw = proc.stdout or b""
    if proc.returncode != 0 or len(raw) < 2:
        out["note"] = ("no audio track decoded from this file — "
                       "the waveform lane stays empty rather "
                       "than drawing fake silence")
        return out
    samples = np.frombuffer(raw[:len(raw) // 2 * 2],
                            dtype="<i2").astype(np.float64) / 32768.0
    cap = int(rate * float(max_seconds))
    truncated = samples.size > cap
    if truncated:
        samples = samples[:cap]
    peaks = peaks_from_samples(samples, buckets)
    out.update(peaks)
    out["has_audio"] = True
    out["duration"] = round(samples.size / rate, 3)
    out["note"] = ("audio waveform measured from the first "
                   "audio track (mono mixdown)"
                   + ("; truncated to the first "
                      f"{max_seconds:g}s" if truncated else ""))
    return out


def job_audio_source(job_dir):
    """(path, note): the movie in a job folder carrying audio.

    Only ``source.<container>`` counts -- pass movies are silent
    by design and a relit/color movie would double-apply a
    previous render's audio timing. The probe decides; a source
    movie without an audio stream returns (None, named note).
    """
    if not job_dir or not os.path.isdir(str(job_dir)):
        return None, "no job folder to take audio from"
    for ext in _VIDEO_EXTS:
        cand = os.path.join(str(job_dir), "source" + ext)
        if os.path.isfile(cand):
            from . import io_utils
            info = io_utils.probe_video_fidelity(cand)
            if info.get("has_audio"):
                codecs = ", ".join(info.get("audio_codecs") or [])
                return cand, (f"source{ext} carries the original "
                              f"audio ({codecs or 'unknown codec'})")
            if info.get("probed"):
                return None, (f"source{ext} has no audio track — "
                              "this export is silent")
            return cand, (f"source{ext} audio could not be "
                          "probed (no ffprobe); mux will try and "
                          "name the result")
    return None, ("job has no source movie (sequence/EXR job) — "
                  "there is no audio in the folder to carry, "
                  "so this export is silent; mux the original "
                  "clip's audio in your editor")


def _run(cmd):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=600)
    except Exception as exc:
        return False, str(exc)
    if proc.returncode == 0:
        return True, ""
    tail = [ln.strip() for ln in (proc.stderr or "").splitlines()
            if ln.strip()]
    return False, tail[-1] if tail else f"ffmpeg exit {proc.returncode}"


def mux_audio(video_path, audio_source, out_path=None,
              start=0.0, duration=None):
    """Mux ``audio_source``'s first audio track onto a movie.

    Tries stream copy (bit-identical passthrough) first, then a
    container-appropriate re-encode. Returns a truth dict:
    {ok, mode: copy|reencode|none, note}. On failure the silent
    movie is left exactly as it was -- a failed mux never
    destroys a finished render.
    """
    result = {"ok": False, "mode": "none", "note": ""}
    if not video_path or not os.path.isfile(str(video_path)):
        result["note"] = "no finished movie to mux audio onto"
        return result
    if not audio_source or not os.path.isfile(str(audio_source)):
        result["note"] = "no audio source file to mux from"
        return result
    exe = _ffmpeg()
    if not exe:
        result["note"] = ("ffmpeg not available — export stays "
                          "silent (install ffmpeg to carry audio)")
        return result
    out_path = str(out_path or video_path)
    ext = os.path.splitext(out_path)[1].lower().lstrip(".")
    start = max(0.0, float(start or 0.0)) \
        if math.isfinite(float(start or 0.0)) else 0.0
    folder = os.path.dirname(os.path.abspath(out_path))
    fd, tmp = tempfile.mkstemp(prefix=".amvfx_mux_",
                               suffix="." + (ext or "mp4"),
                               dir=folder)
    os.close(fd)
    os.remove(tmp)

    def attempt(codec_args):
        cmd = [exe, "-y", "-i", str(video_path)]
        if start:
            cmd += ["-ss", f"{start:.3f}"]
        cmd += ["-i", str(audio_source),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy"] + codec_args
        if duration and float(duration) > 0:
            cmd += ["-t", f"{float(duration):.3f}"]
        cmd += ["-shortest", tmp]
        ok, err = _run(cmd)
        if ok and os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, out_path)
            return True, ""
        if os.path.exists(tmp):
            os.remove(tmp)
        return False, err

    ok, copy_err = attempt(["-c:a", "copy"])
    if ok:
        result.update(ok=True, mode="copy", note=(
            "original audio passed through bit-identical "
            "(stream copy)"))
        return result
    fallback = _FALLBACK_CODEC.get(ext, "aac")
    ok, enc_err = attempt(["-c:a", fallback, "-b:a", "192k"])
    if ok:
        result.update(ok=True, mode="reencode", note=(
            f"audio carried, re-encoded to {fallback} "
            f"(stream copy refused by the {ext or 'output'} "
            f"container: {copy_err})"))
        return result
    result["note"] = (
        "audio mux failed — export is silent "
        f"(copy: {copy_err}; {fallback}: {enc_err})")
    return result


def carry_job_audio(video_path, job_dir, duration=None,
                    start=0.0):
    """Mux a job's source audio onto a finished render movie.

    Returns the truth dict (mode/note) for the render record +
    UI status line. Sequence renders never reach here.
    """
    source, note = job_audio_source(job_dir)
    if source is None:
        return {"ok": False, "mode": "none", "note": note,
                "source": None}
    # Muxing a file onto itself would read/write the same path;
    # the source movie already carries its audio.
    if os.path.abspath(str(video_path)) == os.path.abspath(source):
        return {"ok": True, "mode": "copy",
                "note": "source movie already carries the "
                        "original audio",
                "source": source}
    result = mux_audio(video_path, source, duration=duration,
                       start=start)
    result["source"] = source
    result["note"] = f"{note}; {result['note']}"
    if start:
        # Work-area render: audio trimmed to the same range.
        result["note"] += (
            f"; audio starts {float(start):.3f}s into the "
            "source (work area)")
        result["start"] = float(start)
    return result
