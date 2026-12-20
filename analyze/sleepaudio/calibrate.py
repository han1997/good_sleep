"""Offline calibration from human audit labels.

Reads every ``session-*/report/summary.json`` plus its ``labels.csv`` and answers
three questions:

1. How often is the automatic label wrong, and what does it get confused with
   (confusion matrix for events, tally for suspected gaps)?
2. For each wrong label, which rule threshold did it sit closest to, and would
   a small single-threshold change have fixed it (in-sample suggestion only)?
3. Export labelled events as a flat CSV so a data-driven classifier can be
   trained later, once there are enough labels.

Nothing here changes the analyzer or the app; it only writes a report and CSVs.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime as _dt
import json
from pathlib import Path
from typing import Any

from . import appapi, view
from .config import Config
from .events import _classify

EVENT_KINDS = ("snore", "talk", "cough")
ACTUAL_COLS = ("snore", "talk", "cough", "breath", "env", "unclear")
LABEL_NAMES = {
    "gap": "确认是间隙",
    "snore": "鼾声", "talk": "梦话", "cough": "咳嗽", "breath": "呼吸声",
    "env": "环境声", "unclear": "听不清", "noise": "噪声",
    "notgap": "不是间隙", "long": "安静超过 45 秒", "other": "期间有声音",
}
# Labels that a rule of the current classifier could produce (env ~ noise).
SCORABLE = ("snore", "talk", "cough", "env")
MIN_TRAIN = 20      # below this the threshold search reports "not enough data"
MIN_GAIN = 2        # a threshold change must fix at least this many labels

# (config field, feature key, readable name, unit)
_RULES_SPEC: dict[str, list[tuple[str, str, str, str]]] = {
    "talk": [
        ("talk_min_s", "duration_s", "时长", "s"), ("talk_max_s", "duration_s", "时长", "s"),
        ("talk_min_zcr", "zcr", "过零率", ""), ("talk_max_zcr", "zcr", "过零率", ""),
        ("talk_min_centroid", "centroid", "质心", "Hz"), ("talk_max_centroid", "centroid", "质心", "Hz"),
        ("talk_min_flatness", "flatness", "平坦度", ""),
    ],
    "snore": [
        ("snore_min_s", "duration_s", "时长", "s"),
        ("snore_min_lf", "lf_ratio", "低频占比", ""),
        ("snore_max_hf", "hf_ratio", "高频占比", ""),
        ("snore_max_zcr", "zcr", "过零率", ""),
        ("snore_max_flatness", "flatness", "平坦度", ""),
    ],
    "cough": [
        ("cough_max_s", "duration_s", "时长", "s"),
        ("cough_min_hf", "hf_ratio", "高频占比", ""),
        ("cough_min_zcr", "zcr", "过零率", ""),
        ("cough_min_flatness", "flatness", "平坦度", ""),
    ],
}

# One row per tunable threshold: config field -> (feature key, label, unit)
_TUNABLES: list[tuple[str, str, str, str]] = [
    (field, feat, name, unit)
    for kind in ("snore", "cough", "talk")
    for field, feat, name, unit in _RULES_SPEC[kind]
]

FEATURE_FIELDS = (
    "duration_s", "rms_db", "rel_db", "zcr", "centroid",
    "lf_ratio", "hf_ratio", "tonality", "flux", "flatness", "bandwidth", "confidence",
)


def _event_key(ev: dict[str, Any]) -> str:
    return "%s@%s" % (ev.get("kind"), round(float(ev.get("start") or 0.0), 2))


def _clock(start_sec: int, offset: float) -> str:
    t = (int(start_sec or 0) + int(round(offset))) % 86400
    return "%02d:%02d:%02d" % (t // 3600, (t % 3600) // 60, t % 60)


def discover_sessions(root: str | Path) -> list[Path]:
    """A single session dir, or every session-* dir under root, oldest first."""
    p = Path(root)
    if (p / "report" / "summary.json").is_file():
        return [p]
    found: list[Path] = []
    try:
        for child in p.iterdir():
            if child.is_dir() and child.name.startswith("session-") and (child / "report" / "summary.json").is_file():
                found.append(child)
    except OSError:
        return []
    return sorted(found, key=lambda d: (d.name, str(d)))


def _find_event(events: list[dict[str, Any]], kind: str, start: float) -> dict[str, Any] | None:
    for ev in events:
        if ev.get("kind") == kind and abs(float(ev.get("start") or 0.0) - start) <= 0.011:
            return ev
    return None


def load_records(root: str | Path) -> dict[str, Any]:
    """Collect labelled event and gap rows from every session under root."""
    sessions = discover_sessions(root)
    events_rows: list[dict[str, Any]] = []
    gap_rows: list[dict[str, Any]] = []
    labeled_sessions = 0
    for session in sessions:
        try:
            summary = json.loads((session / "report" / "summary.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        labels = appapi.read_labels(session)
        if not labels:
            continue
        labeled_sessions += 1
        raw_events = [e for e in summary.get("events") or [] if isinstance(e, dict)]
        raw_gaps = [g for g in summary.get("suspected_gaps") or [] if isinstance(g, dict)]
        start_sec = view.start_seconds(summary) or 0
        for lab in labels:
            key = lab["key"]
            kind, _, start_raw = key.partition("@")
            try:
                start = float(start_raw)
            except ValueError:
                continue
            actual = lab["label"] if lab["v"] == "wrong" else kind
            if kind == "gap":
                gap = None
                for g in raw_gaps:
                    if abs(float(g.get("start") or 0.0) - start) <= 0.011:
                        gap = g
                        break
                gap_rows.append({
                    "session": session.name, "key": key, "clock": _clock(start_sec, start),
                    "start_s": round(start, 2), "verdict": lab["v"], "actual_kind": actual,
                    "duration_s": round(float((gap or {}).get("gap_s") or 0.0), 2),
                    "after_kind": (gap or {}).get("after_kind") or "",
                    "confidence": (gap or {}).get("confidence"),
                })
                continue
            ev = _find_event(raw_events, kind, start)
            row: dict[str, Any] = {
                "session": session.name, "key": key, "clock": _clock(start_sec, start),
                "auto_kind": kind, "actual_kind": actual, "verdict": lab["v"],
                "corrected": lab["v"] == "wrong",
                "start_s": round(float((ev or {}).get("start") or start), 2),
            }
            for f in FEATURE_FIELDS:
                val = (ev or {}).get("duration" if f == "duration_s" else f)
                row[f] = round(float(val), 3) if isinstance(val, (int, float)) else None
            events_rows.append(row)
    return {"sessions": len(sessions), "labeled_sessions": labeled_sessions,
            "events": events_rows, "gaps": gap_rows}


def confusion(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    cols = list(ACTUAL_COLS)
    for r in rows:
        if r["actual_kind"] not in cols:
            cols.append(r["actual_kind"])
    matrix: dict[str, dict[str, int]] = {}
    for auto in EVENT_KINDS:
        matrix[auto] = {col: 0 for col in cols}
        for r in rows:
            if r["auto_kind"] == auto:
                matrix[auto][r["actual_kind"]] = matrix[auto].get(r["actual_kind"], 0) + 1
    return matrix


def _features(row: dict[str, Any]) -> dict[str, float] | None:
    need = ("duration_s", "zcr", "centroid", "lf_ratio", "hf_ratio", "flatness")
    if any(row.get(k) is None for k in need):
        return None
    return {
        "dur": row["duration_s"], "zcr": row["zcr"], "centroid": row["centroid"],
        "lf_ratio": row["lf_ratio"], "hf_ratio": row["hf_ratio"], "flatness": row["flatness"],
    }


def _predict(row: dict[str, Any], cfg: Config) -> str | None:
    feats = _features(row)
    if feats is None:
        return None
    dur = feats.pop("dur")
    return _classify(dur, feats, cfg)


def _score(rows: list[dict[str, Any]], cfg: Config) -> int:
    hits = 0
    for r in rows:
        pred = _predict(r, cfg)
        target = "noise" if r["actual_kind"] == "env" else r["actual_kind"]
        if pred == target:
            hits += 1
    return hits


def _violations(row: dict[str, Any], cfg: Config) -> list[str]:
    """Constraints of the *actual* class that this event fails under cfg."""
    actual = row["actual_kind"]
    if actual not in _RULES_SPEC:
        return []
    out = []
    for field, feat, name, unit in _RULES_SPEC[actual]:
        val = row.get(feat)
        thr = getattr(cfg, field)
        if val is None:
            continue
        is_min = "_min_" in field or field.endswith("_min_s")
        bad = (val < thr) if is_min else (val > thr)
        if bad:
            out.append("%s %s %g%s（需%s %g）" % (
                name, "=", val, unit, "≥" if is_min else "≤", thr))
    return out


def suggest_thresholds(rows: list[dict[str, Any]], cfg: Config) -> dict[str, Any]:
    """Single-threshold grid search on labelled events (in-sample, advisory)."""
    usable = [r for r in rows if r["actual_kind"] in SCORABLE and _features(r) is not None]
    n = len(usable)
    baseline = _score(usable, cfg) if usable else 0
    result: dict[str, Any] = {"n": n, "baseline": baseline, "suggestions": [], "needed": MIN_TRAIN}
    if n < MIN_TRAIN:
        return result
    suggestions = []
    for field, feat, name, unit in _TUNABLES:
        current = getattr(cfg, field)
        values = sorted({round(float(r[feat]), 3) for r in usable if isinstance(r.get(feat), (int, float))})
        best = None
        for cand in values:
            if cand == current:
                continue
            if feat in ("lf_ratio", "hf_ratio", "zcr", "flatness") and not (0 <= cand <= 1):
                continue
            if cand <= 0:
                continue
            trial = dataclasses.replace(cfg, **{field: cand})
            score = _score(usable, trial)
            gain = score - baseline
            if gain >= MIN_GAIN and (best is None or score > best[1]):
                best = (cand, score, gain)
        if best:
            suggestions.append({
                "field": field, "name": name, "unit": unit,
                "current": current, "candidate": best[0],
                "before": baseline, "after": best[1], "gain": best[2], "n": n,
            })
    suggestions.sort(key=lambda s: (-s["gain"], s["field"]))
    result["suggestions"] = suggestions
    return result


def _fmt_num(v: Any, digits: int = 2) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return ("%." + str(digits) + "f") % v
    return str(v)


def render_markdown(data: dict[str, Any], calibration: dict[str, Any], suggestions: dict[str, Any],
                    cfg: Config) -> str:
    events = data["events"]
    gaps = data["gaps"]
    right = sum(1 for r in events if not r["corrected"])
    wrong = len(events) - right
    gap_right = sum(1 for g in gaps if g["verdict"] == "right")
    lines: list[str] = []
    add = lines.append
    add("# 核验标签校准报告")
    add("")
    add("- 生成时间：%s" % _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    add("- 扫描会话：%d 个（其中有标签 %d 个）" % (data["sessions"], data["labeled_sessions"]))
    add("- 事件标签：%d 条（判对 %d / 判错 %d）；间隙标签：%d 条（判对 %d / 判错 %d）"
        % (len(events), right, wrong, len(gaps), gap_right, len(gaps) - gap_right))
    add("")
    add("## 1. 事件混淆矩阵（行 = 自动判定，列 = 人工实际类型）")
    add("")
    matrix = confusion(events)
    cols = list(next(iter(matrix.values())).keys()) if matrix else list(ACTUAL_COLS)
    add("| 自动 \\ 实际 | " + " | ".join(LABEL_NAMES.get(c, c) for c in cols) + " | 合计 | 判对率 |")
    add("|---|" + "---|" * (len(cols) + 2))
    for auto in EVENT_KINDS:
        row = matrix.get(auto, {})
        total = sum(row.values())
        ok = row.get(auto, 0)
        rate = ("%.0f%%" % (ok * 100.0 / total)) if total else "—"
        add("| " + LABEL_NAMES[auto] + " | " + " | ".join(str(row.get(c, 0)) for c in cols)
            + " | %d | %s |" % (total, rate))
    if events:
        add("")
        add("> 判对率 = 该自动类型中被人工确认正确的比例；只在已核验样本上统计，不代表全夜准确率"
            "（核验队列偏向低置信度片段）。")
    else:
        add("")
        add("> 还没有任何事件标签。打开 App 的「报告 → 开始核验」听几段并判对/判错后，重新运行本脚本即可。")
    add("")

    add("## 2. 间隙核验")
    add("")
    if gaps:
        tally: dict[str, int] = {}
        for g in gaps:
            tally[g["actual_kind"]] = tally.get(g["actual_kind"], 0) + 1
        add("| 实际判定 | 条数 |")
        add("|---|---|")
        for k, v in sorted(tally.items(), key=lambda kv: -kv[1]):
            add("| %s | %d |" % (LABEL_NAMES.get(k, k), v))
        add("")
        add("> 标为“不是间隙 / 期间有声音 / 呼吸声”的候选间隙会在 App 统计中移除；"
            "“安静超过 45 秒 / 听不清”保留在候选里。")
    else:
        add("> 还没有间隙标签。")
    add("")

    add("## 3. 误判样本与阈值余量")
    add("")
    bad = [r for r in events if r["corrected"]]
    if not bad:
        add("> 暂无判错样本。")
    else:
        add("| 会话 | 时间 | 自动 → 实际 | 时长 s | LF | HF | ZCR | 平坦度 | 质心 Hz | 置信度 | 当前规则会判为 | 不满足实际类型的约束 |")
        add("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for r in bad:
            pred = _predict(r, cfg)
            viol = "；".join(_violations(r, cfg)) or (
                "规则无此类型（按噪声/无规则处理）" if r["actual_kind"] not in _RULES_SPEC else "—")
            add("| %s | %s | %s → %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["session"], r["clock"], LABEL_NAMES.get(r["auto_kind"], r["auto_kind"]),
                LABEL_NAMES.get(r["actual_kind"], r["actual_kind"]),
                _fmt_num(r["duration_s"], 2), _fmt_num(r["lf_ratio"], 2), _fmt_num(r["hf_ratio"], 2),
                _fmt_num(r["zcr"], 3), _fmt_num(r["flatness"], 3), _fmt_num(r["centroid"], 0),
                _fmt_num(r["confidence"], 2), LABEL_NAMES.get(pred or "", pred or "—"),
                viol or "—"))
    add("")

    add("## 4. 阈值反推建议（单阈值、样本内）")
    add("")
    add("- 可评估标签：%d 条（实际类型为鼾声/梦话/咳嗽/环境声且特征完整；呼吸声/听不清没有对应规则输出，已排除）"
        % suggestions["n"])
    if suggestions["n"] < suggestions["needed"]:
        add("- 需要至少 %d 条可评估标签才给出阈值建议；当前 %d 条，暂不做阈值调整。"
            % (suggestions["needed"], suggestions["n"]))
    else:
        base = suggestions["baseline"]
        add("- 当前规则在这 %d 条上判对 %d 条（样本内一致率 %.0f%%）。"
            % (suggestions["n"], base, base * 100.0 / suggestions["n"]))
        if not suggestions["suggestions"]:
            add("- 没有单个阈值在样本内带来 ≥%d 条的净提升；保持现值。" % MIN_GAIN)
        else:
            add("- 以下为逐阈值单独搜索的最优候选（仅样本内提示，需留出夜晚验证，不要直接照搬）：")
            add("")
            add("| 阈值 | 当前 → 建议 | 判对（前 → 后） | 净提升 |")
            add("|---|---|---|---|")
            for s in suggestions["suggestions"]:
                add("| %s（%s） | %s → %s | %d → %d / %d | +%d |" % (
                    s["field"], s["name"], _fmt_num(s["current"], 3), _fmt_num(s["candidate"], 3),
                    s["before"], s["after"], s["n"], s["gain"]))
            add("")
            add("> 单阈值调整只是在已核验样本上减少错误，可能过拟合；变更前建议用未参与调参的完整夜晚复核。")
    add("")

    add("## 5. 训练数据导出（先校准，再训练）")
    add("")
    add("- `labeled_events.csv`：%d 条事件标签，含原始特征与人工实际类型，可直接作为监督学习样本。" % len(events))
    add("- `labeled_gaps.csv`：%d 条间隙标签。" % len(gaps))
    add("- `calibration.json`：混淆矩阵、误判明细、阈值建议的完整机器可读版本。")
    add("")
    add("> 仅用于个人观察，不构成诊断。数据量建议达到约 100 条事件标签后再训练分类器，并按夜晚留出验证集。")
    add("")
    return "\n".join(lines)


def calibrate(root: str | Path, out: str | Path, cfg: Config | None = None) -> dict[str, Any]:
    """Run calibration and write calibration.md / CSVs / JSON into out."""
    cfg = cfg or Config()
    data = load_records(root)
    matrix = confusion(data["events"])
    suggestions = suggest_thresholds(data["events"], cfg)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)

    ev_fields = ["session", "key", "clock", "auto_kind", "actual_kind", "verdict", "corrected",
                 "start_s"] + list(FEATURE_FIELDS)
    with open(out_dir / "labeled_events.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=ev_fields, lineterminator="\n")
        writer.writeheader()
        for r in data["events"]:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in ev_fields})

    gap_fields = ["session", "key", "clock", "verdict", "actual_kind", "start_s", "duration_s",
                  "after_kind", "confidence"]
    with open(out_dir / "labeled_gaps.csv", "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=gap_fields, lineterminator="\n")
        writer.writeheader()
        for r in data["gaps"]:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in gap_fields})

    md = render_markdown(data, matrix, suggestions, cfg)
    md_path = out_dir / "calibration.md"
    md_path.write_text(md, encoding="utf-8")
    summary = {
        "generated_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sessions": data["sessions"],
        "labeled_sessions": data["labeled_sessions"],
        "event_labels": len(data["events"]),
        "gap_labels": len(data["gaps"]),
        "confusion": matrix,
        "suggestions": suggestions,
        "config": cfg.to_dict(),
    }
    (out_dir / "calibration.json").write_text(
        json.dumps({"summary": summary, "events": data["events"], "gaps": data["gaps"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return {"markdown": str(md_path), "out": str(out_dir), **summary}
