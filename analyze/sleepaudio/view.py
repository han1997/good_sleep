"""Presentation data shared by the generated report, playback, and index pages.

The night is shown on wall-clock time when the recorder left a start time, and
on "from recording start" otherwise. Everything here is derived from `result`,
so the report, the playback track and the NAS index cannot disagree.
"""
from __future__ import annotations

import datetime as _dt
from typing import Any


def clock(seconds: float) -> str:
    """H:MM:SS for an offset (or absolute second-of-day)."""
    t = max(0, int(round(seconds)))
    h, rem = divmod(t, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}"


def span(seconds: float) -> str:
    """Duration-style clock: 7:52:03 / 12:04."""
    t = max(0, int(round(seconds)))
    h, rem = divmod(t, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60:02d}:{rem % 60:02d}"


def human(seconds: float) -> str:
    """7 小时 52 分 / 52 分 / 8 小时."""
    t = max(0, int(round(seconds)))
    h, m = divmod(t, 3600)
    m //= 60
    if h and m:
        return f"{h} 小时 {m} 分"
    if h:
        return f"{h} 小时"
    return f"{m} 分"


def local_clock(value: Any) -> str:
    """HH:MM:SS from meta.start_iso, or '' when the recorder left none."""
    if not isinstance(value, str) or len(value) < 19:
        return ""
    return value[11:19]


def start_seconds(result: dict[str, Any]) -> int | None:
    """Second-of-day of the first sample, or None for bare audio files."""
    start_iso = (result.get("session") or {}).get("start_iso")
    if not isinstance(start_iso, str):
        return None
    try:
        stamp = _dt.datetime.strptime(start_iso[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return stamp.hour * 3600 + stamp.minute * 60 + stamp.second


def date_label(result: dict[str, Any]) -> str:
    """12月16日 → 12月17日, or '' when the start date is unknown."""
    start_iso = (result.get("session") or {}).get("start_iso")
    if not isinstance(start_iso, str):
        return ""
    try:
        start = _dt.datetime.strptime(start_iso[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    end = start + _dt.timedelta(seconds=float(result.get("duration_s") or 0.0))
    return f"{start.month}月{start.day}日 → {end.month}月{end.day}日"


def timeline(result: dict[str, Any], bin_s: float = 60.0) -> dict[str, Any]:
    """Bins and marks the browser needs to draw the whole night."""
    duration = max(1.0, float(result.get("duration_s") or 1.0))
    n_bins = max(1, int(duration / bin_s + 0.999))
    density = [0.0] * n_bins
    marks: list[list[Any]] = []

    for ev in result.get("events") or []:
        start = float(ev["start"])
        dur = float(ev["duration"])
        kind = str(ev["kind"])
        if kind == "snore":
            end = start + dur
            b = min(n_bins - 1, int(start / bin_s))
            t = start
            while t < end and b < n_bins:
                stop = min(end, (b + 1) * bin_s)
                density[b] += stop - t
                t = stop
                b += 1
        else:
            marks.append([round(start, 2), round(dur, 2), kind])

    gaps = [[round(float(g["start"]), 2), round(float(g["gap_s"]), 2)]
            for g in result.get("suspected_gaps") or []]
    return {
        "duration": round(duration, 2),
        "startSec": start_seconds(result),
        "density": [round(v, 1) for v in density],
        "gaps": gaps,
        "marks": marks,
        "binS": bin_s,
    }


def noise_verdict(db: float | None) -> str:
    if db is None:
        return "没有底噪数据"
    if db > -60:
        return "偏吵：检查风扇/电视/人声"
    if db < -78:
        return "偏低：麦克风孔可能被挡"
    return "正常房间范围"
