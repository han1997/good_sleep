"""JSON API and static app shell for the good_sleep v2 mobile App.

Mounted on the same HTTP port as the report viewer (see watch.py):

    GET    /app/                       App UI (static files in ./appui)
    GET    /api/ping                   liveness + night count
    GET    /api/nights[?limit=N]       analyzed nights, newest first, App model
    GET    /api/nights/<session>       one night
    GET    /api/nights/<session>/labels
    POST   /api/nights/<session>/labels   {key, verdict, label} | {key, remove:true}
    DELETE /api/nights/<session>/labels   clear all labels of that night

Analysis-job endpoints live in webapi.py (/api/status, /api/analyze) and are
routed there below. The NAS web page does not record; audio comes from the phone App.

The App model mirrors what prototype/mobile/mobile.js renders, so the UI only
needs to hydrate an array instead of translating fields on every render. All
values come from the same summary.json the report and listen pages use.

Labels are the only writable data. They live next to the report as
``<session>/labels.csv`` (one row per judged item, rewritten atomically), so a
re-analysis never touches them and they travel with the session folder.
"""
from __future__ import annotations

import datetime as _dt
import csv
import io
import json
import re
import threading
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote

from .config import Config
from .events import merge_episodes
from . import view, webapi

APP_DIR = Path(__file__).resolve().parent / "appui"
MAX_NIGHTS = 12
MAX_LIMIT = 200
AUDIT_KINDS = ("snore", "talk", "cough")
GAP_LABELS = ("notgap", "long", "other", "breath", "unclear")
EVENT_LABELS = ("talk", "cough", "snore", "breath", "env", "unclear")
SESSION_RE = re.compile(r"^session-[A-Za-z0-9._-]+$")
KEY_RE = re.compile(r"^(snore|talk|cough|gap)@\d+(?:\.\d+)?$")
LABELS_HEADER = ["key", "kind", "verdict", "label", "start_s", "updated_at"]
_LABEL_LOCK = threading.Lock()

STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _clip_name(prefix: str, start: float) -> str:
    return f"{prefix}-{int(round(float(start) * 10)):06d}.wav"


def _report_dir(session: Path) -> Path:
    return session / "report"


def _load_summary(session: Path) -> dict[str, Any] | None:
    path = _report_dir(session) / "summary.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("duration_s"):
        return None
    return data


def _session_start_key(session: Path) -> float:
    """Sort key = when the night was recorded, not the folder name.

    Real sessions are named session-YYYYMMDD-HHMMSS, but test/parity folders
    (session-parity-*) would sort after every timestamp as plain strings.
    Prefer meta.json's start_epoch_ms, then summary.session.start_iso, then a
    timestamp in the name, then the report mtime.
    """
    try:
        meta = json.loads((session / "meta.json").read_text(encoding="utf-8"))
        epoch = meta.get("start_epoch_ms")
        if isinstance(epoch, (int, float)):
            return float(epoch)
    except (OSError, ValueError):
        pass
    try:
        summary = json.loads((_report_dir(session) / "summary.json").read_text(encoding="utf-8"))
        iso = (summary.get("session") or {}).get("start_iso")
        if isinstance(iso, str) and len(iso) >= 19:
            return _dt.datetime.strptime(iso[:19], "%Y-%m-%d %H:%M:%S").timestamp()
    except (OSError, ValueError, TypeError):
        pass
    m = re.search(r"(\d{8})-(\d{6})", session.name)
    if m:
        try:
            return _dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").timestamp()
        except ValueError:
            pass
    try:
        return (_report_dir(session) / "summary.json").stat().st_mtime
    except OSError:
        return 0.0


def _sessions(root: Path) -> list[Path]:
    """Sessions that have a readable report, oldest first (by recording time)."""
    try:
        children = list(root.iterdir())
    except OSError:
        return []
    found = [
        p for p in children
        if p.is_dir() and SESSION_RE.match(p.name)
        and (_report_dir(p) / "summary.json").is_file()
    ]
    return sorted(found, key=lambda p: (_session_start_key(p), p.name))


def _clips_in(session: Path) -> set[str]:
    try:
        return {p.name for p in (_report_dir(session) / "clips").glob("*.wav")}
    except OSError:
        return set()


def _part_list(session: Path, duration: float) -> list[dict[str, float]]:
    """Recording segments present on disk; falls back to the 5-minute grid."""
    rows: list[dict[str, float]] = []
    acc = 0.0
    try:
        parts = sorted(session.glob("part-*.wav"))
    except OSError:
        parts = []
    for p in parts:
        try:
            with wave.open(str(p), "rb") as wf:
                dur = wf.getnframes() / float(wf.getframerate() or 1)
        except (OSError, EOFError, wave.Error):
            continue
        if dur <= 0:
            continue
        rows.append({"start": round(acc, 2), "end": round(acc + dur, 2)})
        acc += dur
    if not rows and duration > 0:
        s = 0.0
        while s < duration - 0.5:
            e = min(duration, s + 300.0)
            rows.append({"start": round(s, 2), "end": round(e, 2)})
            s += 300.0
    return rows


def _clock_hhmm(sec: int) -> str:
    sec = int(sec) % 86400
    return f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"


def _short_date(result: dict[str, Any], session_name: str) -> str:
    start_iso = (result.get("session") or {}).get("start_iso")
    if not isinstance(start_iso, str) or len(start_iso) < 10:
        return session_name
    try:
        start = _dt.datetime.strptime(start_iso[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return session_name
    end = start + _dt.timedelta(seconds=float(result.get("duration_s") or 0.0))
    return f"{start.month}.{start.day} → {end.month}.{end.day}"


def _analyzed_hm(result: dict[str, Any]) -> str:
    raw = result.get("analyzed_at")
    if not isinstance(raw, str):
        return ""
    return raw[11:16] if len(raw) >= 16 and raw[10] == " " else raw


def _episodes(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows = result.get("episodes")
    if not isinstance(rows, list) or not rows:
        events = [e for e in result.get("events") or [] if isinstance(e, dict)]
        rows = merge_episodes(events, Config())
    return [e for e in rows if isinstance(e, dict) and e.get("kind") in AUDIT_KINDS]


def _event_clip(session: Path, clips: set[str], kind: str, start: float) -> str | None:
    name = _clip_name(kind, start)
    if name in clips:
        return "/" + quote(session.name, safe="") + "/report/clips/" + name
    return None


def build_night(session: Path, no: int) -> dict[str, Any] | None:
    """One night in the shape the App renders. ``no`` is 1-based, oldest = 1."""
    result = _load_summary(session)
    if result is None:
        return None
    duration = float(result.get("duration_s") or 0.0)
    clips = _clips_in(session)
    base = "/" + quote(session.name, safe="") + "/report/"
    start_sec = view.start_seconds(result)

    # ---- events (merged episodes; these are what the browse tabs list) ----
    events: list[dict[str, Any]] = []
    for i, ep in enumerate(_episodes(result)):
        start = float(ep.get("start") or 0.0)
        events.append({
            "id": "e%d" % i,
            "key": "%s@%s" % (ep["kind"], round(start, 2)),
            "kind": ep["kind"],
            "start": round(start, 2),
            "dur": round(float(ep.get("duration") or 0.0), 2),
            "rel_db": round(float(ep.get("rel_db") or 0.0), 1),
            "lf": round(float(ep.get("lf_ratio") or 0.0), 2),
            "hf": round(float(ep.get("hf_ratio") or 0.0), 2),
            "conf": round(float(ep.get("confidence") or 0.5), 2),
            "merged": max(0, int(ep.get("n", 1)) - 1),
            "clip": _event_clip(session, clips, ep["kind"], start),
        })
    events.sort(key=lambda e: e["start"])

    # ---- suspected gaps ----
    gaps: list[dict[str, Any]] = []
    for g in result.get("suspected_gaps") or []:
        start = float(g.get("start") or 0.0)
        gaps.append({
            "key": "gap@%s" % round(start, 2),
            "kind": "gap",
            "start": round(start, 2),
            "dur": round(float(g.get("gap_s") or 0.0), 2),
            "after": g.get("after_kind") or "snore",
            "margin_db": round(float(g.get("quiet_margin_db") or 0.0), 1),
            "conf": round(float(g.get("confidence") or 0.5), 2),
            "clip": _event_clip(session, clips, "gap", start),
        })

    # ---- audit queue: least certain raw events that actually have a clip ----
    cfg = Config()
    raw = [e for e in result.get("events") or [] if e.get("kind") in AUDIT_KINDS]
    raw.sort(key=lambda e: (e.get("confidence", 0.5), e.get("start", 0.0)))
    audit: list[dict[str, Any]] = []
    for ev in raw:
        if len(audit) >= cfg.max_audit_clips:
            break
        start = float(ev.get("start") or 0.0)
        name = _clip_name("check", start)
        if name not in clips:
            continue
        audit.append({
            "id": "a%d" % len(audit),
            "key": "%s@%s" % (ev["kind"], round(start, 2)),
            "kind": ev["kind"],
            "start": round(start, 2),
            "dur": round(float(ev.get("duration") or 0.0), 2),
            "rel_db": round(float(ev.get("rel_db") or 0.0), 1),
            "lf": round(float(ev.get("lf_ratio") or 0.0), 2),
            "hf": round(float(ev.get("hf_ratio") or 0.0), 2),
            "conf": round(float(ev.get("confidence") or 0.5), 2),
            "merged": 0,
            "clip": "/" + quote(session.name, safe="") + "/report/clips/" + name,
        })

    # ---- timeline density (seconds of snore per 60 s bin) ----
    density = view.timeline(result, 60.0).get("density", [])
    snore_episodes = sum(1 for e in events if e["kind"] == "snore")
    talk_episodes = sum(1 for e in events if e["kind"] == "talk")
    cough_episodes = sum(1 for e in events if e["kind"] == "cough")
    snore_s = float(result.get("snore_s") or 0.0)
    talk_s = float(result.get("talk_s") or 0.0)
    cough_s = float(result.get("cough_s") or 0.0)
    gap_s = float(result.get("suspected_gap_total_s") or 0.0)
    audible_s = snore_s + talk_s + cough_s
    cue_s = audible_s + gap_s
    part_list = _part_list(session, duration)
    floor = result.get("noise_floor_db")
    floor = round(float(floor), 1) if isinstance(floor, (int, float)) else None
    note = (result.get("note") or "").strip()

    listen_url = base + "listen.html" if (_report_dir(session) / "listen.html").is_file() else None
    reg = {
        "id": session.name,
        "no": no,
        "label": "第 %d 夜" % no,
        "date": view.date_label(result) or session.name,
        "shortDate": _short_date(result, session.name),
        "plan": note or "夜间录音",
        "startClock": _clock_hhmm(start_sec) if start_sec is not None else "00:00",
        "endClock": _clock_hhmm(int(start_sec or 0) + int(round(duration))),
        "analyzedAt": _analyzed_hm(result),
        "startSec": start_sec if start_sec is not None else 0,
        "duration": round(duration, 1),
        "noiseFloor": floor,
        "session": session.name,
    }
    return {
        "id": session.name,
        "reg": reg,
        "events": events,
        "gaps": gaps,
        "audit": audit,
        "density": density,
        "parts": len(part_list),
        "partList": part_list,
        "stats": {
            "duration": round(duration, 1),
            "snoreS": round(snore_s, 1),
            "snorePct": round(float(result.get("snore_pct") or 0.0), 1),
            "snoreEpisodes": snore_episodes,
            "talkS": round(talk_s, 1),
            "talkEpisodes": talk_episodes,
            "coughS": round(cough_s, 1),
            "coughEpisodes": cough_episodes,
            "gaps": len(gaps),
            "longestGap": round(float(result.get("longest_gap_s") or 0.0), 1),
            "audit": len(audit),
            "audibleS": round(audible_s, 1),
            "cueS": round(cue_s, 1),
            "cueShare": (cue_s / duration) if duration else 0.0,
        },
        "links": {
            "report": base + "report.html",
            "listen": listen_url,
            "events": base + "events.csv",
            "summary": base + "summary.json",
        },
        "warnings": result.get("warnings") or [],
        "labels": read_labels(session),
        "generatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def build_nights(root: Path, limit: int = MAX_NIGHTS) -> list[dict[str, Any]]:
    """Newest first; ``limit`` caps how many full nights are returned."""
    found = _sessions(root)
    total = len(found)
    picked = list(reversed(found))[:max(1, limit)]
    nights: list[dict[str, Any]] = []
    for idx, session in enumerate(picked):
        no = total - idx
        night = build_night(session, no)
        if night is not None:
            nights.append(night)
    return nights


# --------------------------------------------------------------------------
# labels.csv (the only writable store)
# --------------------------------------------------------------------------

def labels_path(session: Path) -> Path:
    return session / "labels.csv"


def read_labels(session: Path) -> list[dict[str, Any]]:
    path = labels_path(session)
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                key = (row.get("key") or "").strip()
                verdict = (row.get("verdict") or "").strip()
                if not key or verdict not in ("right", "wrong"):
                    continue
                item: dict[str, Any] = {"key": key, "v": verdict}
                if verdict == "wrong":
                    item["label"] = (row.get("label") or "").strip()
                out.append(item)
    except (OSError, csv.Error, UnicodeDecodeError):
        return []
    return out


def _write_labels(session: Path, rows: list[dict[str, Any]]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=LABELS_HEADER, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in LABELS_HEADER})
    path = labels_path(session)
    tmp = path.with_suffix(".csv.tmp")
    tmp.write_text(buf.getvalue(), encoding="utf-8")
    tmp.replace(path)


def _rows_from_labels(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    rows = []
    for it in items:
        key = it["key"]
        kind, _, start = key.partition("@")
        rows.append({
            "key": key,
            "kind": kind,
            "verdict": it["v"],
            "label": it.get("label", "") if it["v"] == "wrong" else "",
            "start_s": start,
            "updated_at": it.get("updated_at") or now,
        })
    return rows


def _clean_label(key: Any, verdict: Any, label: Any) -> tuple[str, str, str] | None:
    if not isinstance(key, str) or not KEY_RE.match(key):
        return None
    if verdict not in ("right", "wrong"):
        return None
    kind = key.split("@", 1)[0]
    if verdict == "right":
        return key, "right", ""
    if not isinstance(label, str):
        return None
    allowed = GAP_LABELS if kind == "gap" else tuple(x for x in EVENT_LABELS if x != kind)
    if label not in allowed:
        return None
    return key, "wrong", label


def apply_label(session: Path, payload: dict[str, Any]) -> tuple[int, Any]:
    """Apply one judge/undo/reset. Returns (http_status, payload)."""
    with _LABEL_LOCK:
        current = read_labels(session)
        if payload.get("reset"):
            _write_labels(session, [])
            return 200, {"ok": True, "labels": []}
        key = payload.get("key")
        if payload.get("remove"):
            if not isinstance(key, str):
                return 400, {"ok": False, "error": "key required"}
            kept = [x for x in current if x["key"] != key]
            _write_labels(session, _rows_from_labels(kept))
            return 200, {"ok": True, "labels": kept}
        cleaned = _clean_label(key, payload.get("verdict"), payload.get("label"))
        if cleaned is None:
            return 400, {"ok": False, "error": "invalid label"}
        key, verdict, label = cleaned
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        rows = _rows_from_labels(current)
        rows = [r for r in rows if r["key"] != key]
        kind, _, start = key.partition("@")
        rows.append({
            "key": key, "kind": kind, "verdict": verdict, "label": label,
            "start_s": start, "updated_at": now,
        })
        _write_labels(session, rows)
        return 200, {"ok": True, "labels": read_labels(session)}


# --------------------------------------------------------------------------
# HTTP glue
# --------------------------------------------------------------------------

def _send(handler, status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(body)))
    for k, v in (extra or {}).items():
        handler.send_header(k, v)
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass


def _json(handler, status: int, obj: Any) -> None:
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _send(handler, status, body, "application/json; charset=utf-8")


def _serve_static(handler, path: str) -> bool:
    if path in ("/app", "/app/"):
        rel = "index.html"
    elif path.startswith("/app/"):
        rel = path[len("/app/"):]
    else:
        return False
    clean = rel.replace("\\", "/").lstrip("/")
    if not clean or ".." in clean.split("/"):
        _send(handler, 404, b"not found", "text/plain; charset=utf-8")
        return True
    base = APP_DIR.resolve()
    target = (base / clean).resolve()
    if base != target and base not in target.parents:
        _send(handler, 404, b"not found", "text/plain; charset=utf-8")
        return True
    ctype = STATIC_TYPES.get(target.suffix.lower())
    if ctype is None or not target.is_file():
        _send(handler, 404, b"not found", "text/plain; charset=utf-8")
        return True
    try:
        body = target.read_bytes()
    except OSError:
        _send(handler, 404, b"not found", "text/plain; charset=utf-8")
        return True
    _send(handler, 200, body, ctype)
    return True


def _session_from_path(root: Path, sid: str) -> Path | None:
    if not SESSION_RE.match(sid):
        return None
    session = root / sid
    if not session.is_dir() or not (_report_dir(session) / "summary.json").is_file():
        return None
    return session


def handle_get(handler, parsed, root: Path) -> bool:
    """Return True when the request was served by the App API / static shell."""
    path = parsed.path
    if path == "/app" or path.startswith("/app/"):
        return _serve_static(handler, path)
    if not path.startswith("/api/"):
        return False
    if path in ("/api/status", "/api/info"):
        return webapi.handle_get(handler, parsed, root)

    parts = [p for p in path.split("/") if p]
    try:
        if path == "/api/ping":
            nights = _sessions(root)
            _json(handler, 200, {
                "ok": True, "app": "good_sleep", "nights": len(nights),
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            })
            return True
        if path == "/api/nights":
            limit_raw = parse_qs(parsed.query).get("limit", [str(MAX_NIGHTS)])[0]
            try:
                limit = max(1, min(MAX_LIMIT, int(limit_raw)))
            except ValueError:
                limit = MAX_NIGHTS
            nights = build_nights(root, limit)
            _json(handler, 200, {
                "ok": True, "nights": nights,
                "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            })
            return True
        if len(parts) == 3 and parts[:2] == ["api", "nights"]:
            session = _session_from_path(root, parts[2])
            if session is None:
                _json(handler, 404, {"ok": False, "error": "night not found"})
                return True
            found = _sessions(root)
            no = next((i + 1 for i, p in enumerate(found) if p.name == session.name), 1)
            night = build_night(session, no)
            if night is None:
                _json(handler, 404, {"ok": False, "error": "night not readable"})
            else:
                _json(handler, 200, {"ok": True, "night": night})
            return True
        if len(parts) == 4 and parts[:2] == ["api", "nights"] and parts[3] == "labels":
            session = _session_from_path(root, parts[2])
            if session is None:
                _json(handler, 404, {"ok": False, "error": "night not found"})
                return True
            _json(handler, 200, {"ok": True, "labels": read_labels(session)})
            return True
    except Exception as exc:  # never take the report server down for an API bug
        _json(handler, 500, {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"})
        return True
    _json(handler, 404, {"ok": False, "error": "unknown api"})
    return True


def _drain_body(handler, limit: int = 65536) -> None:
    """Read and drop a small rejected request body so the socket closes cleanly."""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > limit:
        return
    try:
        while length > 0:
            buf = handler.rfile.read(min(65536, length))
            if not buf:
                break
            length -= len(buf)
    except OSError:
        pass


def handle_post(handler, parsed, root: Path) -> bool:
    """POST/DELETE /api/nights/<session>/labels and /api/analyze."""
    path = parsed.path
    if not path.startswith("/api/"):
        return False
    if path == "/api/analyze":
        return webapi.handle_post(handler, parsed, root)
    parts = [p for p in path.split("/") if p]
    if not (len(parts) == 4 and parts[:2] == ["api", "nights"] and parts[3] == "labels"):
        _drain_body(handler)
        _json(handler, 404, {"ok": False, "error": "unknown api"})
        return True
    method = getattr(handler, "command", "POST")
    session = _session_from_path(root, parts[2])
    if session is None:
        _json(handler, 404, {"ok": False, "error": "night not found"})
        return True
    if method == "DELETE":
        status, payload = apply_label(session, {"reset": True})
        _json(handler, status, payload)
        return True
    ctype = (handler.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
        _json(handler, 415, {"ok": False, "error": "application/json required"})
        return True
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > 8192:
        _json(handler, 400, {"ok": False, "error": "invalid body size"})
        return True
    try:
        raw = handler.rfile.read(length)
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        _json(handler, 400, {"ok": False, "error": "invalid json"})
        return True
    if not isinstance(payload, dict):
        _json(handler, 400, {"ok": False, "error": "object expected"})
        return True
    try:
        status, out = apply_label(session, payload)
    except OSError as exc:
        _json(handler, 500, {"ok": False, "error": f"write failed: {exc}"})
        return True
    _json(handler, status, out)
    return True
