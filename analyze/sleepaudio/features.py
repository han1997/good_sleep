"""Vectorised frame features for long night recordings."""
from __future__ import annotations

import numpy as np


def frames_from_block(block: np.ndarray, carry: np.ndarray, frame_len: int, hop_len: int):
    """Slice a block into overlapping frames, returning the new carry.

    `carry` holds the samples still needed from the previous block.
    """
    buf = np.concatenate((carry, block)) if carry.size else block
    if buf.size < frame_len:
        return np.empty((0, frame_len), dtype=np.float32), buf
    n = 1 + (buf.size - frame_len) // hop_len
    view = np.lib.stride_tricks.sliding_window_view(buf, frame_len)
    frames = view[::hop_len][:n]
    carry = buf[n * hop_len:]
    return frames, carry


def batch_features(
    frames: np.ndarray,
    sample_rate: int,
    prev_power: np.ndarray | None = None,
):
    """Return per-frame rms_db, zcr, centroid, lf_ratio, flux, and last power."""
    if frames.shape[0] == 0:
        empty = np.empty(0, dtype=np.float32)
        return {"rms_db": empty, "zcr": empty, "centroid": empty,
                "lf_ratio": empty, "flux": empty}, prev_power

    x = frames.astype(np.float32, copy=False)
    rms = np.sqrt(np.mean(x * x, axis=1))
    rms_db = 20.0 * np.log10(rms + 1e-9)
    zcr = np.mean(np.abs(np.diff(np.signbit(x), axis=1)), axis=1)

    window = np.hanning(x.shape[1]).astype(np.float32)
    power = np.abs(np.fft.rfft(x * window, axis=1)) ** 2
    freqs = np.fft.rfftfreq(x.shape[1], 1.0 / sample_rate)
    total = np.sum(power, axis=1) + 1e-12
    centroid = (power @ freqs) / total
    lf_ratio = np.sum(power[:, freqs < 500.0], axis=1) / total
    # Bite vs breath: coughs are broadband bursts, snores are low and tonal.
    hf_ratio = np.sum(power[:, freqs >= 2000.0], axis=1) / total
    tonality = np.max(power, axis=1) / (np.mean(power, axis=1) + 1e-12)
    peak_hz = freqs[np.argmax(power, axis=1)]

    flatness = np.exp(np.mean(np.log(power + 1e-12), axis=1)) / (np.mean(power, axis=1) + 1e-12)
    bandwidth = np.sqrt(np.sum(((freqs[None, :] - centroid[:, None]) ** 2) * power, axis=1) / total)

    mag = np.sqrt(power)
    if prev_power is not None and prev_power.shape == mag.shape:
        prev_mag = np.vstack((np.sqrt(prev_power)[None, :], mag[:-1]))
    elif prev_power is not None:
        prev_mag = np.vstack((np.sqrt(prev_power)[None, :], mag[:-1]))
    else:
        prev_mag = np.vstack((mag[:1], mag[:-1]))
    flux = np.mean(np.maximum(0.0, mag - prev_mag), axis=1)
    flux = flux / (np.mean(mag, axis=1) + 1e-9)

    feats = {
        "rms_db": rms_db.astype(np.float32),
        "zcr": zcr.astype(np.float32),
        "centroid": centroid.astype(np.float32),
        "lf_ratio": lf_ratio.astype(np.float32),
        "hf_ratio": hf_ratio.astype(np.float32),
        "tonality": tonality.astype(np.float32),
        "peak_hz": peak_hz.astype(np.float32),
        "flux": flux.astype(np.float32),
        "flatness": flatness.astype(np.float32),
        "bandwidth": bandwidth.astype(np.float32),
    }
    return feats, power[-1].astype(np.float32)


def noise_floor_curve(
    rms_db: np.ndarray,
    frames_per_s: float,
    window_s: float = 10.0,
    smooth_windows: int = 6,
    percentile: float = 10.0,
) -> np.ndarray:
    """Robust local noise floor, upsampled back to frame rate."""
    n = rms_db.size
    if n == 0:
        return np.empty(0, dtype=np.float32)
    win = max(1, int(round(frames_per_s * window_s)))
    pad = (-n) % win
    padded = np.pad(rms_db, (0, pad), mode="edge")
    blocks = padded.reshape(-1, win)
    floor = np.percentile(blocks, percentile, axis=1)

    if smooth_windows > 1:
        k = np.ones(smooth_windows) / smooth_windows
        pad2 = smooth_windows - 1
        floor = np.convolve(np.pad(floor, pad2, mode="edge"), k, mode="same")[pad2:pad2 + floor.size]

    floor = np.repeat(floor, win)[:n]
    return floor.astype(np.float32)
