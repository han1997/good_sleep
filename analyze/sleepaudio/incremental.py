"""Incremental analysis of a session that is still being uploaded.

Each finished segment is analyzed on its own; events and per-second levels are
merged into a state file, so a report can be regenerated while the night runs.
Cross-segment gaps are detected on the merged timeline, which is why the
per-second levels are kept instead of frame features.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .config import Config
from .events import attach_events, load_features, merge_episodes, suspected_gaps

STATE_NAME = "analysis-state.npz"
META_NAME = "analysis-state.json"

# Bump when detection (trigger/merge), features, or labels change: stored events
# came from the old code, so every session must be re-analyzed.
STATE_VERSION = 5


def wav_complete(path: Path) -> bool:
    """True when the WAV data chunk is fully written (writer closed it)."""
    try:
        size = path.stat().st_size
        if size < 44:
            return False
        with path.open("rb") as fh:
            head = fh.read(44)
        if head[0:4] != b"RIFF" or head[8:12] != b"WAVE":
            return False
        data_len = struct.unpack("<I", head[40:44])[0]
        return data_len > 0 and data_len == size - 44
    except OSError:
        return False


@dataclass
class State:
    parts: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    sec_max: list[float] = field(default_factory=list)
    sec_floor: list[float] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return float(len(self.sec_max))


def _paths(session: Path) -> tuple[Path, Path]:
    return session / STATE_NAME, session / META_NAME


def load_state(session: Path) -> State:
    npz, meta = _paths(session)
    if not npz.exists() or not meta.exists():
        return State()
    info = json.loads(meta.read_text(encoding="utf-8"))
    if info.get("version") != STATE_VERSION:
        return State()
    data = np.load(npz)
    return State(
        parts=info.get("parts", []),
        events=info.get("events", []),
        sec_max=data["sec_max"].tolist(),
        sec_floor=data["sec_floor"].tolist(),
    )


def save_state(session: Path, state: State) -> None:
    npz, meta = _paths(session)
    np.savez_compressed(
        npz,
        sec_max=np.asarray(state.sec_max, dtype=np.float32),
        sec_floor=np.asarray(state.sec_floor, dtype=np.float32),
    )
    meta.write_text(json.dumps({
        "version": STATE_VERSION,
        "parts": state.parts,
        "events": state.events,
    }, ensure_ascii=False), encoding="utf-8")


def add_part(state: State, path: Path, cfg: Config) -> bool:
    """Analyze one segment and append it to the state; False if already done."""
    name = path.name
    if any(p["file"] == name for p in state.parts):
        return False

    offset = state.duration
    feats = load_features(str(path), cfg)
    events, sec_max, sec_floor = attach_events(feats, cfg)

    for ev in events:
        row = ev.to_dict()
        row["id"] = len(state.events)
        row["start"] = round(row["start"] + offset, 3)
        row["end"] = round(row["end"] + offset, 3)
        row["part"] = name
        state.events.append(row)

    # Keep full float32 precision: the merged timeline must match a batch run.
    state.sec_max.extend(sec_max.tolist())
    state.sec_floor.extend(sec_floor.tolist())
    state.parts.append({
        "file": name,
        "offset_s": round(offset, 2),
        "duration_s": round(float(sec_max.size), 2),
    })
    return True


def build_result(state: State, cfg: Config, label: str,
                 session_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    sec_max = np.asarray(state.sec_max, dtype=np.float32)
    sec_floor = np.asarray(state.sec_floor, dtype=np.float32)
    events = sorted(state.events, key=lambda e: e["start"])
    gaps = suspected_gaps(events, sec_max, sec_floor, cfg)
    duration = float(sec_max.size)

    counts: dict[str, int] = {}
    for ev in events:
        counts[ev["kind"]] = counts.get(ev["kind"], 0) + 1
    snore_s = sum(ev["duration"] for ev in events if ev["kind"] == "snore")
    talk_s = sum(ev["duration"] for ev in events if ev["kind"] == "talk")
    cough_s = sum(ev["duration"] for ev in events if ev["kind"] == "cough")

    meta = session_meta or {}
    warnings: list[str] = []
    if meta.get("silent_s") and int(meta["silent_s"]) >= 60:
        warnings.append(f"整段静音 {meta['silent_s']}s：麦克风可能被占用或被系统静音")
    if meta.get("error"):
        warnings.append(f"录音端报告错误：{meta['error']}")
    if meta.get("audio_source") and meta["audio_source"] != "UNPROCESSED":
        if meta["audio_source"] == "browser-webaudio":
            warnings.append(
                "本晚由浏览器网页录音：浏览器或系统可能做了 AGC/降噪，绝对音量与手机 App 不可直接比较")
        else:
            warnings.append(
                f"音频源是 {meta['audio_source']}，可能带 AGC/降噪，绝对音量不可比")
    if meta and meta.get("partial", True):
        warnings.append("录音仍在进行，报告会随新分段更新")

    return {
        "path": label,
        "duration_s": round(duration, 2),
        "config": cfg.to_dict(),
        "noise_floor_db": round(float(np.median(sec_floor)), 1) if sec_floor.size else None,
        "counts": counts,
        "snore_s": round(snore_s, 1),
        "snore_pct": round(100.0 * snore_s / duration, 2) if duration else 0.0,
        "talk_s": round(talk_s, 1),
        "cough_s": round(cough_s, 1),
        "events": events,
        "episodes": merge_episodes(events, cfg),
        "suspected_gaps": gaps,
        "suspected_gap_count": len(gaps),
        "suspected_gap_total_s": round(sum(g["gap_s"] for g in gaps), 1),
        "longest_gap_s": round(max((g["gap_s"] for g in gaps), default=0.0), 1),
        "suspected_per_hour": round(len(gaps) / (duration / 3600.0), 2) if duration else 0.0,
        "segments": len(state.parts),
        "session": {
            k: meta.get(k) for k in (
                "device", "start_iso", "duration_s", "sample_rate",
                "audio_source", "battery_start", "battery_end", "silent_s", "error",
            ) if k in meta
        },
        "warnings": warnings,
    }


def session_meta(session: Path) -> dict[str, Any]:
    path = session / "meta.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
