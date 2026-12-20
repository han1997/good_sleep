"""Analysis-job API for the NAS web App (the web page does not record).

Mounted on the App report server (watch.py) and routed from appapi:

    GET  /api/status     analysis job / pending sessions / info snapshot
    POST /api/analyze    {session?}  analyze a pending session on the NAS

Overnight recordings are captured by the phone App and uploaded to the NAS;
the web page is read-only for audio. It can still trigger the normal watcher /
analyzer pipeline for sessions waiting to be analyzed (uploaded without a
report, interrupted upload, etc.).
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from .config import Config

APP_VERSION = "1.1.0"
SESSION_RE = re.compile(r"^session-[A-Za-z0-9._-]+$")
SAMPLE_RATE = 16000
BYTES_PER_SEC = SAMPLE_RATE * 2
MAX_JSON = 8192
PENDING_LIMIT = 20

# Serializes report generation between the watch loop and API-triggered jobs.
ANALYZE_LOCK = threading.RLock()

_LOCK = threading.RLock()
_JOB: dict[str, Any] = {
    "state": "idle", "session": "", "error": "", "result": None,
    "started_at": "", "finished_at": "", "started_ts": 0.0,
}
_QUEUE: list[str] = []
_CFG: Config = Config()


def configure(cfg: Config) -> None:
    """Called by watch() so API jobs use the same thresholds as the watcher."""
    global _CFG
    _CFG = cfg


# --------------------------------------------------------------------------
# small HTTP helpers (kept local so appapi can import us without a cycle)
# --------------------------------------------------------------------------

def _send(handler, status: int, body: bytes, ctype: str) -> None:
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        if getattr(handler, "command", "GET") != "HEAD":
            handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
        pass


def _json(handler, status: int, obj: Any) -> None:
    _send(handler, status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
          "application/json; charset=utf-8")


def _read_json(handler) -> tuple[int, dict[str, Any] | None]:
    ctype = (handler.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length < 0 or length > MAX_JSON:
        return 400, None
    # Drain any body even when the request is rejected, otherwise closing the
    # socket with unread bytes resets the connection on Windows.
    raw = b""
    try:
        if length:
            raw = handler.rfile.read(length)
    except OSError:
        return 400, None
    if ctype != "application/json":
        return 415, None
    if length <= 0 or not raw:
        return 400, None
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return 400, None
    if not isinstance(payload, dict):
        return 400, None
    return 200, payload


def _iso(epoch_ms: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch_ms / 1000.0))


def _pending(root: Path) -> list[dict[str, Any]]:
    """Sessions with raw audio but no report yet (uploaded via WebDAV or interrupted)."""
    try:
        children = list(Path(root).iterdir())
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for path in children:
        name = path.name
        if not path.is_dir() or not SESSION_RE.match(name):
            continue
        if (path / "report" / "summary.json").is_file():
            continue
        try:
            parts = sorted(p for p in path.glob("part-*.wav") if p.is_file())
        except OSError:
            parts = []
        if not parts:
            continue
        total_bytes = 0
        seconds = 0.0
        for p in parts:
            try:
                size = p.stat().st_size
            except OSError:
                continue
            total_bytes += size
            if size > 44:
                seconds += (size - 44) / float(BYTES_PER_SEC)
        meta: dict[str, Any] = {}
        try:
            meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        start_ms = meta.get("start_epoch_ms")
        if not isinstance(start_ms, (int, float)):
            try:
                start_ms = path.stat().st_mtime * 1000.0
            except OSError:
                start_ms = time.time() * 1000.0
        rows.append({
            "session": name,
            "parts": len(parts),
            "bytes": total_bytes,
            "seconds": round(seconds, 1),
            "at": _iso(start_ms),
            "startMs": int(start_ms),
            "partial": bool(meta.get("partial", False)),
        })
    rows.sort(key=lambda r: r["startMs"], reverse=True)
    return rows[:PENDING_LIMIT]


# --------------------------------------------------------------------------
# analysis job (one at a time, shared lock with watch loop)
# --------------------------------------------------------------------------

def _job_snapshot() -> dict[str, Any]:
    with _LOCK:
        job = dict(_JOB)
        if job["state"] == "analyzing" and job["started_ts"]:
            job["elapsed_s"] = round(max(0.0, time.time() - job["started_ts"]), 1)
        else:
            job["elapsed_s"] = 0.0
        job.pop("started_ts", None)
        return job


def _run_job(root: Path, session: str) -> None:
    global _JOB
    with _LOCK:
        _JOB.update({
            "state": "analyzing", "session": session, "error": "", "result": None,
            "started_at": _iso(time.time() * 1000.0), "finished_at": "",
            "started_ts": time.time(),
        })
    result: dict[str, Any] | None = None
    error = ""
    try:
        from .watch import analyze_session  # lazy: watch imports appapi -> webapi
        session_path = Path(root) / session
        with ANALYZE_LOCK:
            info = analyze_session(session_path, _CFG)
        if info.get("skipped"):
            error = "没有可分析的分段（录音为空或太短）"
        else:
            report_dir = session_path / "report"
            listen = report_dir / "listen.html"
            result = {
                "session": session,
                "duration_s": round(float(info.get("duration_s") or 0.0), 1),
                "gaps": int(info.get("gaps") or 0),
                "report_url": "/%s/report/report.html" % session,
                "listen_url": ("/%s/report/listen.html" % session) if listen.is_file() else None,
                "analyzed_at": _iso(time.time() * 1000.0),
            }
    except Exception as exc:  # one bad night must not kill the API server
        error = "%s: %s" % (exc.__class__.__name__, exc)
    with _LOCK:
        _JOB.update({
            "state": "error" if error else "done", "session": session,
            "error": error, "result": result,
            "finished_at": _iso(time.time() * 1000.0), "started_ts": 0.0,
        })
        nxt = _QUEUE.pop(0) if _QUEUE else ""
    if nxt:
        _enqueue_and_start(Path(root), nxt)


def _enqueue_and_start(root: Path, session: str) -> tuple[bool, str]:
    """Queue a session for analysis; returns (ok, error)."""
    with _LOCK:
        if _JOB["state"] == "analyzing":
            if session not in _QUEUE and session != _JOB["session"]:
                _QUEUE.append(session)
            return True, ""
        _JOB.update({
            "state": "analyzing", "session": session, "error": "", "result": None,
            "started_at": _iso(time.time() * 1000.0), "finished_at": "",
            "started_ts": 0.0,
        })
    threading.Thread(target=_run_job, args=(Path(root), session), daemon=True,
                     name="gs-analyze").start()
    return True, ""


def _has_parts(session_path: Path) -> bool:
    try:
        return any(session_path.glob("part-*.wav"))
    except OSError:
        return False


# --------------------------------------------------------------------------
# HTTP entry points
# --------------------------------------------------------------------------

def _status_payload(root: Path) -> dict[str, Any]:
    return {
        "ok": True,
        "job": _job_snapshot(),
        "queued": list(_QUEUE),
        "pending": _pending(root),
        "info": {
            "version": APP_VERSION,
            "sampleRate": SAMPLE_RATE,
            "maxLimit": 200,
        },
    }


def handle_get(handler, parsed, root: Path) -> bool:
    path = parsed.path
    if path not in ("/api/status", "/api/info"):
        return False
    try:
        _json(handler, 200, _status_payload(root))
    except Exception as exc:
        _json(handler, 500, {"ok": False, "error": "%s: %s" % (exc.__class__.__name__, exc)})
    return True


def handle_post(handler, parsed, root: Path) -> bool:
    path = parsed.path
    if path != "/api/analyze":
        return False
    status, payload = _read_json(handler)
    if payload is None:
        _json(handler, status, {"ok": False, "error": "application/json object required"})
        return True
    sid = str(payload.get("session") or "")
    if not sid:
        rows = _pending(root)
        if not rows:
            _json(handler, 400, {"ok": False, "error": "没有待分析的录音"})
            return True
        sid = rows[0]["session"]
    if not SESSION_RE.match(sid):
        _json(handler, 400, {"ok": False, "error": "invalid session"})
        return True
    session_path = Path(root) / sid
    if not session_path.is_dir() or not _has_parts(session_path):
        _json(handler, 404, {"ok": False, "error": "session has no audio parts"})
        return True
    _enqueue_and_start(Path(root), sid)
    _json(handler, 200, {"ok": True, "session": sid, "job": _job_snapshot()})
    return True
