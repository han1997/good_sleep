"""ffmpeg-backed audio I/O: stream mono float32 PCM, cut clips, probe."""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Iterator, Sequence

import numpy as np

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"


def require_ffmpeg() -> None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH; install it first")


def is_wav(path: str | Path) -> bool:
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
        return head[0:4] == b"RIFF" and head[8:12] == b"WAVE"
    except OSError:
        return False


def wav_params(path: str | Path) -> tuple[int, int, int]:
    """(sample_rate, channels, sample_width) from the WAV header."""
    with wave.open(str(path), "rb") as wf:
        return wf.getframerate(), wf.getnchannels(), wf.getsampwidth()


def _wav_blocks(path: str | Path, sample_rate: int, block_s: float) -> Iterator[np.ndarray]:
    """Stream mono float32 from a PCM16/24/32 WAV, resampling-free."""
    with wave.open(str(path), "rb") as wf:
        rate = wf.getframerate()
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        frames = max(1, int(rate * block_s))
        while True:
            raw = wf.readframes(frames)
            if not raw:
                break
            if width == 2:
                x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
            elif width == 4:
                x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
            elif width == 1:
                x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                raise RuntimeError(f"unsupported sample width {width}")
            if channels > 1:
                x = x.reshape(-1, channels).mean(axis=1)
            if rate != sample_rate:
                raise RuntimeError(
                    f"{Path(path).name}: {rate} Hz, expected {sample_rate} Hz")
            yield x


def _write_wav(path: str | Path, samples: np.ndarray, sample_rate: int) -> None:
    pcm = np.clip(samples * 32768.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def normalize_wav(path: str | Path, target_peak_db: float = -3.0,
                  max_gain_db: float = 40.0) -> float:
    """Peak-normalize a PCM16 WAV in place; return the gain applied in dB.

    Playback only: the analyzer's dB values stay relative to the raw file.
    """
    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2:
            return 0.0
        channels = wf.getnchannels()
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if not raw:
        return 0.0
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    peak = float(np.abs(x).max())
    if peak <= 1e-7:
        return 0.0
    gain_db = min(max_gain_db, target_peak_db - 20.0 * float(np.log10(peak)))
    if gain_db <= 0.05:
        return 0.0
    y = np.clip(x * (10.0 ** (gain_db / 20.0)), -1.0, 1.0)
    pcm = np.clip(y * 32768.0, -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())
    return gain_db


def _read_wav_slice(path: str | Path, start_s: float, end_s: float,
                    sample_rate: int) -> np.ndarray:
    rate, channels, width = wav_params(path)
    if rate != sample_rate:
        raise RuntimeError(f"{Path(path).name}: {rate} Hz, expected {sample_rate} Hz")
    start = max(0, int(start_s * rate))
    count = max(1, int(round((end_s - start_s) * rate)))
    with wave.open(str(path), "rb") as wf:
        wf.setpos(min(start, wf.getnframes()))
        raw = wf.readframes(count)
    if width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x


def probe_duration(path: str | Path) -> float:
    """Duration in seconds (native WAV, ffprobe otherwise)."""
    if is_wav(path):
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate())
    cmd = [
        FFPROBE, "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path),
    ]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    data = json.loads(out)
    return float(data["format"]["duration"])


def session_parts(path: str | Path) -> list[Path]:
    """Sorted `part-*.wav` segments for a session directory."""
    d = Path(path)
    return sorted(d.glob("part-*.wav"))


def iter_pcm(
    source: str | Path | Sequence[str | Path],
    sample_rate: int = 16000,
    block_s: float = 30.0,
) -> Iterator[np.ndarray]:
    """Yield contiguous mono float32 blocks at `sample_rate`.

    `source` is a file, or a sequence of files concatenated in order.
    PCM WAV files are read natively; anything else goes through ffmpeg.
    """
    paths = list(source) if isinstance(source, (list, tuple)) else [source]
    if paths and all(is_wav(p) for p in paths):
        for path in paths:
            yield from _wav_blocks(path, sample_rate, block_s)
        return

    require_ffmpeg()
    list_file: str | None = None
    if isinstance(source, (list, tuple)):
        parts = [Path(p).resolve() for p in source]
        if not parts:
            raise RuntimeError("no input parts")
        fd, list_file = tempfile.mkstemp(prefix="sleepaudio-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for p in parts:
                escaped = str(p).replace("'", "'\\''")
                fh.write(f"file '{escaped}'\n")
        input_args = ["-f", "concat", "-safe", "0", "-i", list_file]
    else:
        input_args = ["-i", str(source)]

    cmd = [FFMPEG, "-v", "error", "-nostdin", *input_args,
           "-f", "f32le", "-acodec", "pcm_f32le",
           "-ac", "1", "-ar", str(sample_rate), "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    block_bytes = int(sample_rate * block_s) * 4
    assert proc.stdout is not None
    try:
        while True:
            raw = proc.stdout.read(block_bytes)
            if not raw:
                break
            usable = len(raw) - (len(raw) % 4)
            if usable:
                yield np.frombuffer(raw[:usable], dtype="<f4").copy()
    finally:
        if proc.stdout:
            proc.stdout.close()
        err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        code = proc.wait()
        if list_file:
            try:
                os.unlink(list_file)
            except OSError:
                pass
        if code != 0:
            raise RuntimeError(f"ffmpeg failed ({code}): {err.strip()[:500]}")


def extract_clip(
    source: str | Path | Sequence[str | Path],
    out_wav: str | Path,
    start_s: float,
    end_s: float,
    sample_rate: int = 16000,
) -> None:
    """Cut [start_s, end_s) into a 16 kHz mono WAV for the report."""
    paths = list(source) if isinstance(source, (list, tuple)) else [source]
    if paths and all(is_wav(p) for p in paths):
        _extract_wav_clip(paths, out_wav, start_s, end_s, sample_rate)
        return

    require_ffmpeg()
    start_s = max(0.0, start_s)
    duration = max(0.15, end_s - start_s)
    list_file: str | None = None
    if isinstance(source, (list, tuple)):
        fd, list_file = tempfile.mkstemp(prefix="sleepaudio-clip-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for p in source:
                escaped = str(Path(p).resolve()).replace("'", "'\\''")
                fh.write(f"file '{escaped}'\n")
        input_args = ["-f", "concat", "-safe", "0", "-i", list_file]
    else:
        input_args = ["-i", str(source)]
    cmd = [
        FFMPEG, "-v", "error", "-y",
        "-ss", f"{start_s:.3f}", "-t", f"{duration:.3f}",
        *input_args,
        "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le",
        str(out_wav),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    finally:
        if list_file:
            try:
                os.unlink(list_file)
            except OSError:
                pass


def _extract_wav_clip(paths: Sequence[str | Path], out_wav: str | Path,
                      start_s: float, end_s: float, sample_rate: int) -> None:
    start_s = max(0.0, start_s)
    end_s = max(start_s + 0.05, end_s)
    pieces: list[np.ndarray] = []
    cursor = 0.0
    for path in paths:
        dur = probe_duration(path)
        seg_start = max(start_s, cursor)
        seg_end = min(end_s, cursor + dur)
        if seg_end > seg_start:
            pieces.append(_read_wav_slice(
                path, seg_start - cursor, seg_end - cursor, sample_rate))
        cursor += dur
        if cursor >= end_s:
            break
    data = np.concatenate(pieces) if pieces else np.zeros(1, dtype=np.float32)
    _write_wav(out_wav, data, sample_rate)
