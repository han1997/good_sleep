"""Streaming analysis: frames -> features -> events -> suspected gaps."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .audio import iter_pcm
from .config import Config
from .features import batch_features, frames_from_block, noise_floor_curve


@dataclass
class Event:
    id: int
    start: float
    end: float
    kind: str
    rms_db: float
    rel_db: float
    zcr: float
    centroid: float
    lf_ratio: float
    hf_ratio: float
    tonality: float
    flux: float
    flatness: float = 0.0
    bandwidth: float = 0.0
    confidence: float = 0.5
    features: dict[str, Any] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "duration": round(self.duration, 3),
            "kind": self.kind,
            "rms_db": round(self.rms_db, 1),
            "rel_db": round(self.rel_db, 1),
            "zcr": round(self.zcr, 3),
            "centroid": round(self.centroid),
            "lf_ratio": round(self.lf_ratio, 3),
            "hf_ratio": round(self.hf_ratio, 3),
            "tonality": round(self.tonality),
            "flux": round(self.flux, 3),
            "flatness": round(self.flatness, 3),
            "bandwidth": round(self.bandwidth),
            "confidence": round(self.confidence, 2),
            **{k: (round(v, 3) if isinstance(v, float) else v)
               for k, v in self.features.items()},
        }


FEATURE_KEYS = ("rms_db", "zcr", "centroid", "lf_ratio", "hf_ratio",
                "tonality", "peak_hz", "flux", "flatness", "bandwidth")


def load_features(source, cfg: Config):
    rms_parts, zcr_parts, cen_parts, lf_parts, flux_parts = [], [], [], [], []
    flat_parts, bw_parts, hf_parts, ton_parts, pk_parts = [], [], [], [], []
    carry = np.empty(0, dtype=np.float32)
    prev_power = None
    for block in iter_pcm(source, cfg.sample_rate):
        frames, carry = frames_from_block(
            block.astype(np.float32, copy=False), carry,
            cfg.frame_len, cfg.hop_len,
        )
        if frames.shape[0] == 0:
            continue
        feats, prev_power = batch_features(frames, cfg.sample_rate, prev_power)
        rms_parts.append(feats["rms_db"])
        zcr_parts.append(feats["zcr"])
        cen_parts.append(feats["centroid"])
        lf_parts.append(feats["lf_ratio"])
        hf_parts.append(feats["hf_ratio"])
        ton_parts.append(feats["tonality"])
        pk_parts.append(feats["peak_hz"])
        flux_parts.append(feats["flux"])
        flat_parts.append(feats["flatness"])
        bw_parts.append(feats["bandwidth"])

    if not rms_parts:
        empty = np.empty(0, dtype=np.float32)
        return {k: empty for k in FEATURE_KEYS}

    return {
        "rms_db": np.concatenate(rms_parts),
        "zcr": np.concatenate(zcr_parts),
        "centroid": np.concatenate(cen_parts),
        "lf_ratio": np.concatenate(lf_parts),
        "hf_ratio": np.concatenate(hf_parts),
        "tonality": np.concatenate(ton_parts),
        "peak_hz": np.concatenate(pk_parts),
        "flux": np.concatenate(flux_parts),
        "flatness": np.concatenate(flat_parts),
        "bandwidth": np.concatenate(bw_parts),
    }


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive frame index runs where mask is true."""
    if mask.size == 0:
        return []
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1) - 1
    return list(zip(starts.tolist(), ends.tolist()))


def _segment(
    mask: np.ndarray,
    times: np.ndarray,
    cfg: Config,
) -> list[tuple[float, float]]:
    runs = _runs(mask)
    if not runs:
        return []
    merged: list[list[float]] = []
    for s, e in runs:
        start, end = float(times[s]), float(times[e]) + cfg.hop_ms / 1000.0
        if merged and start - merged[-1][1] <= cfg.merge_gap_s:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])

    out = []
    for start, end in merged:
        start = max(0.0, start - cfg.pad_s)
        end = end + cfg.pad_s
        if end - start >= cfg.min_event_s:
            out.append((start, end))
    return out


def _classify(dur: float, ev: dict[str, float], cfg: Config) -> str:
    """Label an event from its energy-weighted spectral shape.

    Speech first (long and mid-band), then the snore test (low + tonal),
    then the cough test (broadband burst). A quiet snore breath and a cough
    overlap in duration, so band split — not duration — decides.
    """
    if (cfg.talk_min_s <= dur <= cfg.talk_max_s
            and cfg.talk_min_zcr <= ev["zcr"] <= cfg.talk_max_zcr
            and cfg.talk_min_centroid <= ev["centroid"] <= cfg.talk_max_centroid
            and ev["flatness"] >= cfg.talk_min_flatness):
        return "talk"
    if (dur >= cfg.snore_min_s
            and ev["lf_ratio"] >= cfg.snore_min_lf
            and ev["hf_ratio"] <= cfg.snore_max_hf
            and ev["zcr"] <= cfg.snore_max_zcr
            and ev["flatness"] <= cfg.snore_max_flatness):
        return "snore"
    if (dur <= cfg.cough_max_s
            and ev["hf_ratio"] >= cfg.cough_min_hf
            and ev["zcr"] >= cfg.cough_min_zcr
            and ev["flatness"] >= cfg.cough_min_flatness):
        return "cough"
    return "noise"


# How far a feature must sit past its threshold to count as fully certain.
# Fixed units, not percentages: a 0.10 gap in hf_ratio means the same thing
# whatever the threshold is, and the result spreads instead of piling at 0.
_SLACK_SCALE = {"dur": 0.20, "ratio": 0.10, "zcr": 0.10,
                "centroid": 800.0, "flatness": 0.05}


def _slack(value: float, threshold: float, inside_above: bool, scale: str) -> float:
    span = _SLACK_SCALE[scale]
    gap = (value - threshold) if inside_above else (threshold - value)
    return max(0.0, gap) / span


def _confidence(kind: str, dur: float, ev: dict[str, float], cfg: Config) -> float:
    """0..1: the smallest slack among the rules that admitted this label.

    A value barely past its threshold gives ~0, so the report can list the
    events worth listening to instead of asking for a full audit.
    """
    rules = {
        "snore": [(dur, cfg.snore_min_s, True, "dur"),
                  (ev["lf_ratio"], cfg.snore_min_lf, True, "ratio"),
                  (ev["hf_ratio"], cfg.snore_max_hf, False, "ratio"),
                  (ev["zcr"], cfg.snore_max_zcr, False, "zcr"),
                  (ev["flatness"], cfg.snore_max_flatness, False, "flatness")],
        "cough": [(dur, cfg.cough_max_s, False, "dur"),
                  (ev["hf_ratio"], cfg.cough_min_hf, True, "ratio"),
                  (ev["zcr"], cfg.cough_min_zcr, True, "zcr"),
                  (ev["flatness"], cfg.cough_min_flatness, True, "flatness")],
        "talk": [(dur, cfg.talk_min_s, True, "dur"),
                 (ev["zcr"], cfg.talk_min_zcr, True, "zcr"),
                 (ev["zcr"], cfg.talk_max_zcr, False, "zcr"),
                 (ev["centroid"], cfg.talk_min_centroid, True, "centroid"),
                 (ev["centroid"], cfg.talk_max_centroid, False, "centroid"),
                 (ev["flatness"], cfg.talk_min_flatness, True, "flatness")],
    }.get(kind)
    if not rules:
        return 0.5
    return min(1.0, min(_slack(v, t, up, sc) for v, t, up, sc in rules))


def attach_events(feats, cfg: Config) -> tuple[list[Event], np.ndarray, np.ndarray]:
    rms = feats["rms_db"]
    if rms.size == 0:
        return [], rms, np.empty(0, dtype=np.float32)

    frames_per_s = 1000.0 / cfg.hop_ms
    floor = noise_floor_curve(rms, frames_per_s)
    threshold = np.maximum(floor + cfg.on_db, cfg.abs_floor_db)
    mask = rms > threshold

    times = np.arange(rms.size, dtype=np.float64) * cfg.hop_ms / 1000.0
    spans = _segment(mask, times, cfg)

    sec_max, sec_floor = _per_second(rms, floor, cfg)

    events: list[Event] = []
    for idx, (start, end) in enumerate(spans):
        sel = (times >= start) & (times < end)
        if not np.any(sel):
            continue
        med = _event_features(feats, sel, rms)
        rms_db = float(np.percentile(rms[sel], 90))
        rel_db = rms_db - float(np.median(floor[sel]))
        kind = _classify(end - start, med, cfg)
        events.append(Event(
            id=idx, start=start, end=end, kind=kind,
            confidence=_confidence(kind, end - start, med, cfg),
            rms_db=rms_db, rel_db=rel_db,
            zcr=med["zcr"], centroid=med["centroid"],
            lf_ratio=med["lf_ratio"], hf_ratio=med["hf_ratio"],
            tonality=med["tonality"], flux=med["flux"],
            flatness=med["flatness"], bandwidth=med["bandwidth"],
        ))
    return events, sec_max, sec_floor


def _event_features(feats, sel: np.ndarray, rms: np.ndarray,
                    drop_db: float = 20.0) -> dict[str, float]:
    """Energy-weighted features over the loud frames of an event.

    Plain medians over every frame let the near-silent padding and the
    attack/decay tails dominate, which turned low snores into "coughs":
    a silent frame's spectrum is flat and high, so its median centroid is
    high. Weighting by power keeps the answer about the sound itself.
    """
    peak = float(np.percentile(rms[sel], 90))
    active = sel & (rms >= peak - drop_db)
    w = 10.0 ** (rms[active] / 10.0)
    w = w / w.sum()
    return {
        key: float((feats[key][active] * w).sum())
        for key in ("zcr", "centroid", "lf_ratio", "hf_ratio", "tonality",
                    "flux", "flatness", "bandwidth")
    }


def _per_second(rms: np.ndarray, floor: np.ndarray, cfg: Config):
    """One max-level and one noise-floor value per second.

    Coarse enough to merge cheaply across segments, exact for peak checks
    because a max over a second equals the max over its frames.
    """
    n = max(1, int(np.ceil(rms.size * cfg.hop_ms / 1000.0)))
    idx = np.minimum(n - 1, (np.arange(rms.size) * cfg.hop_ms // 1000).astype(np.int64))
    sec_max = np.full(n, -120.0, dtype=np.float32)
    np.maximum.at(sec_max, idx, rms)
    sums = np.zeros(n, dtype=np.float64)
    counts = np.zeros(n, dtype=np.float64)
    np.add.at(sums, idx, floor)
    np.add.at(counts, idx, 1.0)
    sec_floor = (sums / np.maximum(counts, 1.0)).astype(np.float32)
    return sec_max, sec_floor


def merge_episodes(events: list[dict[str, Any]], cfg: Config) -> list[dict[str, Any]]:
    """Group consecutive same-kind events into episodes.

    One snore is often cut into several 0.3-0.6 s events by the trigger, and
    reporting those as separate snores makes the count meaningless. Events of
    the same kind separated by <= episode_gap_s become one episode; its
    duration is the union, its loudness the loudest event.
    """
    if not events:
        return []
    rows = sorted(events, key=lambda e: e["start"])
    out: list[dict[str, Any]] = []
    for ev in rows:
        last = out[-1] if out else None
        if (last and last["kind"] == ev["kind"]
                and ev["start"] - last["end"] <= cfg.episode_gap_s):
            last["end"] = max(last["end"], ev["end"])
            last["duration"] = round(last["end"] - last["start"], 3)
            last["n"] += 1
            last["rel_db"] = max(last["rel_db"], ev["rel_db"])
            last["confidence"] = max(last["confidence"], ev.get("confidence", 0.5))
            continue
        out.append({
            "start": ev["start"], "end": ev["end"], "duration": ev["duration"],
            "kind": ev["kind"], "rel_db": ev["rel_db"],
            "confidence": ev.get("confidence", 0.5),
            "lf_ratio": ev.get("lf_ratio", 0.0),
            "hf_ratio": ev.get("hf_ratio", 0.0),
            "n": 1,
        })
    return out


def suspected_gaps(events, sec_max: np.ndarray, sec_floor: np.ndarray, cfg: Config):
    """Snore -> quiet gap -> recovery pattern.

    This is a heuristic for *suspected* breathing pauses. Silent hypopneas
    and central events can be missed; it is not a diagnosis or an AHI.
    """
    def field(ev, key):
        return ev.get(key) if isinstance(ev, dict) else getattr(ev, key)

    gaps = []
    for prev, nxt in zip(events, events[1:]):
        gap = field(nxt, "start") - field(prev, "end")
        if not (cfg.gap_min_s <= gap <= cfg.gap_max_s):
            continue
        if field(prev, "kind") != "snore":
            continue
        # Whole seconds strictly inside the gap: ceil start, floor end,
        # otherwise a partial boundary second re-includes the snore peak.
        s = int(np.ceil(max(0.0, field(prev, "end"))))
        e = int(np.floor(min(float(sec_max.size), field(nxt, "start"))))
        if e <= s:
            continue
        peak = float(np.max(sec_max[s:e]))
        quiet_margin = float(np.median(sec_floor[s:e])) + cfg.gap_quiet_margin_db - peak
        if quiet_margin < 0:
            continue
        conf = 0.5
        if gap >= 10.0:
            conf += 0.2
        if quiet_margin >= 10.0:
            conf += 0.2
        if field(nxt, "kind") in {"snore", "talk", "noise", "cough"}:
            conf += 0.1
        gaps.append({
            "start": round(field(prev, "end"), 3),
            "end": round(field(nxt, "start"), 3),
            "gap_s": round(gap, 1),
            "quiet_margin_db": round(quiet_margin, 1),
            "before_id": field(prev, "id"),
            "after_id": field(nxt, "id"),
            "after_kind": field(nxt, "kind"),
            "confidence": round(min(0.95, conf), 2),
        })
    return gaps


def analyze(source, cfg: Config | None = None, label: str | None = None) -> dict[str, Any]:
    cfg = cfg or Config()
    feats = load_features(source, cfg)
    events, sec_max, sec_floor = attach_events(feats, cfg)
    gaps = suspected_gaps(events, sec_max, sec_floor, cfg)

    duration = float(sec_max.size)
    # Sum from the serialized rows so a batch run and an incremental run agree.
    rows = [ev.to_dict() for ev in events]
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["kind"]] = counts.get(row["kind"], 0) + 1

    snore_s = sum(r["duration"] for r in rows if r["kind"] == "snore")
    talk_s = sum(r["duration"] for r in rows if r["kind"] == "talk")
    cough_s = sum(r["duration"] for r in rows if r["kind"] == "cough")
    gap_total = sum(g["gap_s"] for g in gaps)

    return {
        "path": label if label is not None else (source if isinstance(source, str) else ";".join(map(str, source))),
        "duration_s": round(duration, 2),
        "config": cfg.to_dict(),
        "noise_floor_db": round(float(np.median(sec_floor)), 1) if sec_floor.size else None,
        "counts": counts,
        "snore_s": round(snore_s, 1),
        "snore_pct": round(100.0 * snore_s / duration, 2) if duration else 0.0,
        "talk_s": round(talk_s, 1),
        "cough_s": round(cough_s, 1),
        "events": rows,
        "episodes": merge_episodes(rows, cfg),
        "suspected_gaps": gaps,
        "suspected_gap_count": len(gaps),
        "suspected_gap_total_s": round(gap_total, 1),
        "longest_gap_s": round(max((g["gap_s"] for g in gaps), default=0.0), 1),
        "suspected_per_hour": round(len(gaps) / (duration / 3600.0), 2) if duration else 0.0,
    }
