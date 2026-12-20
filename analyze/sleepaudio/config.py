"""Tunable thresholds for the night-audio analyzer.

All thresholds are deliberately conservative: the goal is to surface
candidate events with audio evidence, not to score or diagnose anything.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import json
from pathlib import Path
from typing import Any


@dataclass
class Config:
    sample_rate: int = 16000
    frame_ms: int = 25
    hop_ms: int = 10

    # Segmentation
    on_db: float = 8.0          # dB above the local noise floor
    # Never trigger below this, whatever the local floor says. A quiet mic sits
    # near -90 dBFS, so a high cut throws away real breaths: on the 2026-12-12
    # night a -64 cut kept 2.7 s of snore, -72 kept 36.6 s (median breath gap
    # 4.4 s). Steady hum cannot pass it, because on_db still applies.
    abs_floor_db: float = -72.0
    min_event_s: float = 0.30
    merge_gap_s: float = 0.40
    pad_s: float = 0.10

    # Classification (event-level energy-weighted features)
    # A cough/click is a broadband burst: most energy above 2 kHz, high zero
    # crossings, noise-like spectrum.
    cough_max_s: float = 0.90
    cough_min_zcr: float = 0.25
    cough_min_hf: float = 0.50
    cough_min_flatness: float = 0.15

    # A snore/breath is low and tonal: energy below 500 Hz, little high band,
    # few zero crossings, low spectral flatness. Short breaths count too.
    snore_min_s: float = 0.25
    snore_min_lf: float = 0.45
    snore_max_hf: float = 0.45
    snore_max_zcr: float = 0.40
    snore_max_flatness: float = 0.22

    # Speech: long, mid-band, noisy enough not to be a pure tone.
    talk_min_s: float = 1.50
    talk_max_s: float = 20.0
    talk_min_zcr: float = 0.035
    talk_max_zcr: float = 0.35
    talk_min_centroid: float = 400.0
    talk_max_centroid: float = 4500.0
    talk_min_flatness: float = 0.07

    # Consecutive same-kind events within this quiet gap are one continuous
    # episode. Snoring naturally has short pauses between breaths; 2 s joins
    # that train into one clip without swallowing the longer quiet intervals
    # used by the suspected-breath-gap detector.
    episode_gap_s: float = 2.0

    # Suspected breath-gap events (not apnea diagnosis)
    gap_min_s: float = 8.0
    gap_max_s: float = 45.0
    gap_quiet_margin_db: float = 5.0

    # Clip export
    max_snore_clips: int = 20
    max_talk_clips: int = 30
    max_audit_clips: int = 12
    # Keep two seconds of context around the complete merged episode so the
    # beginning and end of a continuous snore remain easy to judge by ear.
    clip_pad_s: float = 2.0
    max_gap_clip_s: float = 60.0
    # Export clips peak-normalized so quiet nights are audible; measurement
    # fields (rms_db etc.) keep the original, unamplified levels.
    clip_peak_db: float = -3.0
    clip_max_gain_db: float = 40.0

    @property
    def frame_len(self) -> int:
        return int(self.sample_rate * self.frame_ms / 1000)

    @property
    def hop_len(self) -> int:
        return int(self.sample_rate * self.hop_ms / 1000)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, path: str | Path) -> "Config":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"unknown config keys: {sorted(unknown)}")
        return cls(**data)
