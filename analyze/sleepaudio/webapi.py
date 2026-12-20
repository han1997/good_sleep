"""Web recorder + analysis-job API: NAS-side parity for the mobile App.

Mounted on the App report server (watch.py) and routed from appapi:

    POST /api/record/start            {startedAtMs?}  create a session, open part-000.wav
    POST /api/record/chunk?session=ID raw PCM16 LE mono 16 kHz body -> append
    POST /api/record/stop             {session}       finalize meta + analyze in background
    POST /api/record/abort            {session}       discard an active (unfinished) recording
    GET  /api/status                  recorder/job/pending/info snapshot
    POST /api/analyze                 {session?}      analyze a pending session on the NAS

The browser captures PCM (getUserMedia + AudioWorklet), streams it here in
~2 s chunks and the NAS writes the same 16 kHz mono WAV parts the phone App
produces, so the normal watcher / analyzer / App report pipeline is reused.
Only sessions created by ``record/start`` in this process can be aborted;
nothing else on disk is ever deletable through this API.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from .config import Config

APP_VERSION = "1.0.0"
SESSION_RE = re.compile(r"^session-[A-Za-z0-9._-]+$")
SEGMENT_SECONDS = 300
SAMPLE_RATE = 16000
BYTES_PER_SEC = SAMPLE_RATE * 2
MAX_CHUNK = 1024 * 1024
MAX_JSON = 8192
STALE_S = 90.0
PENDING_LIMIT = 20

# Serializes report generation between the watch loop and API-triggered jobs.
ANALYZE_LOCK = threading.RLock()

_LOCK = threading.RLock()
_ACTIVE: dict[str, dict[str, Any]] = {}
_JOB: dict[str, Any] = {
    "state": "idle", "session": "", "error": "", "result": None,
    "started_at": "", "finished_at": "", "started_ts": 0.0,
}
_QUEUE: list[str] = []
_CFG: Config = Config()
_ROOT: Path | None = None
TLS_PORT: int | None = None


def configure(cfg: Config, root: Path | None = None) -> None:
    """Called by watch() so API jobs use the same thresholds as the watcher."""
    global _CFG, _ROOT
    _CFG = cfg
    if root is not None:
        _ROOT = Path(root)


def set_tls_port(port: int | None) -> None:
    global TLS_PORT
    TLS_PORT = port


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


# --------------------------------------------------------------------------
# recording session helpers
# --------------------------------------------------------------------------

def _iso(epoch_ms: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(epoch_ms / 1000.0))


def _part_path(state: dict[str, Any], index: int) -> Path:
    return state["path"] / ("part-%03d.wav" % index)


def _close_part(state: dict[str, Any]) -> None:
    wf = state.get("wf")
    if wf is not None:
        try:
            wf.close()
        except (OSError, wave.Error):
            pass
        state["wf"] = None


def _open_part(state: dict[str, Any], index: int) -> None:
    wf = wave.open(str(_part_path(state, index)), "wb")
    wf.setnchannels(1)
    wf.setsampwidth(2)
    wf.setframerate(SAMPLE_RATE)
    wf.setnframes(0)
    state["wf"] = wf
    state["part"] = index
    state["part_frames"] = 0


def _write_meta(state: dict[str, Any], final: bool) -> None:
    now_ms = time.time() * 1000.0
    start_ms = state["start_ms"]
    frames = state["frames"]
    end_ms = int(time.time() * 1000) if final else int(now_ms)
    meta = {
        "app": "good_sleep web " + APP_VERSION,
        "device": "Web 浏览器",
        "start_epoch_ms": int(start_ms),
        "start_iso": _iso(start_ms),
        "partial": not final,
        "end_epoch_ms": end_ms,
        "duration_s": round(frames / float(SAMPLE_RATE), 1),
        "sample_rate": SAMPLE_RATE,
        "channels": 1,
        "audio_source": "browser-webaudio",
        "silent_s": state.get("silent_s", 0),
        "frames": frames,
        "error": state.get("error", ""),
    }
    path = state["path"] / "meta.json"
    tmp = path.with_name("meta.json.tmp")
    try:
        tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _new_session_name(root: Path) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = "session-" + stamp
    name, n = base, 1
    while (root / name).exists():
        n += 1
        name = "%s-%d" % (base, n)
    return name


def _start_session(root: Path) -> dict[str, Any] | None:
    root = Path(root)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    with _LOCK:
        name = _new_session_name(root)
        path = root / name
        try:
            path.mkdir()
        except OSError:
            return None
        state: dict[str, Any] = {
            "path": path, "session": name, "start_ms": time.time() * 1000.0,
            "frames": 0, "silent_s": 0, "last_chunk": time.time(),
            "part": 0, "part_frames": 0, "wf": None, "error": "",
        }
        try:
            _open_part(state, 0)
        except (OSError, wave.Error):
            shutil.rmtree(path, ignore_errors=True)
            return None
        _write_meta(state, final=False)
        _ACTIVE[name] = state
    return state


def _finalize(state: dict[str, Any]) -> str:
    with _LOCK:
        _close_part(state)
        _write_meta(state, final=True)
        _ACTIVE.pop(state["session"], None)
        return state["session"]


def is_recording(name: str) -> bool:
    with _LOCK:
        return name in _ACTIVE


def reap_stale(root: Path | None = None) -> list[str]:
    """Finalize recordings whose browser stopped sending chunks (tab closed/crashed)."""
    now = time.time()
    finished: list[str] = []
    with _LOCK:
        stale = [st for st in _ACTIVE.values() if now - st["last_chunk"] > STALE_S]
        for st in stale:
            if now - st["last_chunk"] > STALE_S:
                st["error"] = "浏览器录音中断（超过 %d 秒没有收到数据）" % int(STALE_S)
                finished.append(st["session"])
                _close_part(st)
                _write_meta(st, final=True)
                _ACTIVE.pop(st["session"], None)
    for name in finished:
        target = root if root is not None else _ROOT
        if target is not None:
            _enqueue_and_start(Path(target), name)
    return finished


def _active_list() -> list[dict[str, Any]]:
    with _LOCK:
        out = []
        for st in _ACTIVE.values():
            out.append({
                "session": st["session"],
                "seconds": round(st["frames"] / float(SAMPLE_RATE), 1),
                "part": st["part"] + 1,
                "bytes": st["frames"] * 2,
            })
        return out


def _pending(root: Path) -> list[dict[str, Any]]:
    """Sessions with raw audio but no report yet (uploaded via WebDAV or interrupted)."""
    try:
        children = list(Path(root).iterdir())
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    with _LOCK:
        active = set(_ACTIVE)
    for path in children:
        name = path.name
        if not path.is_dir() or not SESSION_RE.match(name) or name in active:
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
    reap_stale(root)
    return {
        "ok": True,
        "job": _job_snapshot(),
        "queued": list(_QUEUE),
        "recording": _active_list(),
        "pending": _pending(root),
        "info": {
            "version": APP_VERSION,
            "segmentSeconds": SEGMENT_SECONDS,
            "sampleRate": SAMPLE_RATE,
            "tls_port": TLS_PORT,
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
    parts = [p for p in path.split("/") if p]
    if not (path.startswith("/api/record/") or path == "/api/analyze"):
        return False

    if len(parts) == 3 and parts[:2] == ["api", "record"] and parts[2] == "chunk":
        _handle_chunk(handler, parsed, root)
        return True

    if len(parts) == 3 and parts[:2] == ["api", "record"] and parts[2] == "start":
        status, payload = _read_json(handler)
        if payload is None:
            _json(handler, status, {"ok": False, "error": "application/json object required"})
            return True
        state = _start_session(root)
        if state is None:
            _json(handler, 500, {"ok": False, "error": "cannot create session on NAS"})
        else:
            _json(handler, 200, {
                "ok": True, "session": state["session"],
                "segmentSeconds": SEGMENT_SECONDS, "sampleRate": SAMPLE_RATE,
            })
        return True

    if len(parts) == 3 and parts[:2] == ["api", "record"] and parts[2] in ("stop", "abort"):
        status, payload = _read_json(handler)
        if payload is None:
            _json(handler, status, {"ok": False, "error": "application/json object required"})
            return True
        sid = str(payload.get("session") or "")
        with _LOCK:
            state = _ACTIVE.get(sid)
        if state is None:
            _json(handler, 404, {"ok": False, "error": "recording not active"})
            return True
        if parts[2] == "abort":
            with _LOCK:
                _close_part(state)
                _ACTIVE.pop(sid, None)
            shutil.rmtree(state["path"], ignore_errors=True)
            _json(handler, 200, {"ok": True, "session": sid, "aborted": True})
            return True
        # stop: finalize (outside per-chunk locking) then analyze in background
        final_name = _finalize(state)
        _enqueue_and_start(Path(root), final_name)
        _json(handler, 200, {"ok": True, "session": final_name, "job": _job_snapshot()})
        return True

    if path == "/api/analyze":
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
        if is_recording(sid):
            _json(handler, 409, {"ok": False, "error": "该夜晚仍在录音中"})
            return True
        _enqueue_and_start(Path(root), sid)
        _json(handler, 200, {"ok": True, "session": sid, "job": _job_snapshot()})
        return True

    _json(handler, 404, {"ok": False, "error": "unknown api"})
    return True


def _handle_chunk(handler, parsed, root: Path) -> None:
    sid = parse_qs(parsed.query).get("session", [""])[0]
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > MAX_CHUNK:
        _json(handler, 400, {"ok": False, "error": "invalid chunk size"})
        return
    # Always drain the body first: replying before reading it resets the
    # connection on Windows and breaks the browser's next fetch.
    data = bytearray()
    remaining = length
    try:
        while remaining > 0:
            buf = handler.rfile.read(min(65536, remaining))
            if not buf:
                break
            data.extend(buf)
            remaining -= len(buf)
    except OSError:
        return
    if len(data) < 2:
        _json(handler, 400, {"ok": False, "error": "empty chunk"})
        return
    if len(data) & 1:
        data = data[:-1]
    try:
        with _LOCK:
            state = _ACTIVE.get(sid)
            if state is None:
                _json(handler, 404, {"ok": False, "error": "recording not active"})
                return
            seg_frames = SEGMENT_SECONDS * SAMPLE_RATE
            if state["part_frames"] + len(data) // 2 > seg_frames and state["part_frames"] > 0:
                _close_part(state)
                _open_part(state, state["part"] + 1)
            state["wf"].writeframes(bytes(data))
            frames = len(data) // 2
            state["frames"] += frames
            state["part_frames"] += frames
            state["last_chunk"] = time.time()
            if not any(data):
                state["silent_s"] += int(frames / SAMPLE_RATE)
            _write_meta(state, final=False)
            out = {
                "ok": True, "session": sid,
                "seconds": round(state["frames"] / float(SAMPLE_RATE), 2),
                "part": state["part"] + 1,
                "bytes": state["frames"] * 2,
            }
    except (OSError, wave.Error) as exc:
        _json(handler, 500, {"ok": False, "error": "write failed: %s" % exc})
        return
    _json(handler, 200, out)
