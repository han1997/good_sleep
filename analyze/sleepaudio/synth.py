"""Synthetic night signal for pipeline tests and demos."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np


def _sawtooth(f0: float, t: np.ndarray, harmonics: int = 8) -> np.ndarray:
    out = np.zeros_like(t)
    for k in range(1, harmonics + 1):
        out += np.sin(2 * np.pi * k * f0 * t) / k
    return out / np.max(np.abs(out) + 1e-9)


def _snore(duration_s: float, sr: int, f0: float = 110.0) -> np.ndarray:
    n = int(duration_s * sr)
    t = np.arange(n) / sr
    env = np.sin(np.pi * t / duration_s) ** 0.6
    tone = _sawtooth(f0, t)
    am = 0.85 + 0.15 * np.sin(2 * np.pi * 3.0 * t)
    return 0.10 * env * tone * am


def _talk(duration_s: float, sr: int) -> np.ndarray:
    """Speech-like: gliding pitch, three formants, syllable bursts, fricatives."""
    n = int(duration_s * sr)
    t = np.arange(n) / sr
    f0 = 120.0 + 55.0 * np.sin(2 * np.pi * 0.7 * t)
    phase = 2 * np.pi * np.cumsum(f0) / sr
    voice = np.sin(phase) + 0.5 * np.sin(2 * phase) + 0.25 * np.sin(3 * phase)
    formant = (0.45 * np.sin(2 * np.pi * 720 * t)
               + 0.30 * np.sin(2 * np.pi * 1220 * t)
               + 0.18 * np.sin(2 * np.pi * 2600 * t))
    syllable_rate = 3.2 + 0.4 * np.sin(2 * np.pi * 0.25 * t)
    syllables = np.clip(np.sin(2 * np.pi * syllable_rate * t) * 1.4, 0.0, 1.0) ** 1.5
    rng = np.random.default_rng(11)
    fricative = rng.standard_normal(n) * (0.25 * (1.0 - syllables))
    env = np.sin(np.pi * t / duration_s) ** 0.3
    signal = (voice + formant) * syllables + fricative
    return 0.055 * signal * env


def _cough(sr: int) -> np.ndarray:
    n = int(0.25 * sr)
    rng = np.random.default_rng(7)
    burst = rng.standard_normal(n)
    env = np.exp(-np.linspace(0, 6, n))
    return 0.18 * burst * env


def _place(buf: np.ndarray, signal: np.ndarray, at_s: float, sr: int) -> None:
    start = int(at_s * sr)
    end = min(buf.size, start + signal.size)
    buf[start:end] += signal[:end - start]


def make_night(path: str | Path, duration_s: float = 180.0, sr: int = 16000) -> Path:
    """One fake night: snores, a quiet gap, sleep talk, a cough, more snores."""
    rng = np.random.default_rng(42)
    buf = rng.standard_normal(int(duration_s * sr)).astype(np.float32) * 0.0006

    for at in np.arange(2.0, 42.0, 2.4):
        _place(buf, _snore(0.85, sr), float(at), sr)
    _place(buf, _snore(1.0, sr), 60.0, sr)
    _place(buf, _talk(3.5, sr), 75.0, sr)
    _place(buf, _cough(sr), 95.0, sr)
    for at in np.arange(105.0, 140.0, 2.4):
        _place(buf, _snore(0.85, sr), float(at), sr)
    _place(buf, _snore(1.0, sr), 150.0, sr)
    _place(buf, _talk(2.5, sr), 165.0, sr)

    peak = float(np.max(np.abs(buf)))
    if peak > 0.99:
        buf *= 0.99 / peak
    pcm = np.clip(buf * 32767, -32768, 32767).astype("<i2")

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path
