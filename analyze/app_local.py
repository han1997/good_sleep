"""On-device JSON API for the Android App (Chaquopy).

The NAS serves ``sleepaudio.appapi`` over HTTP; the phone runs the *same* App
UI inside a WebView, served by ``LocalServer`` over loopback. To keep one
implementation of the night model and of ``labels.csv`` validation, the Java
server forwards every ``/api/*`` request here, and this module delegates to
``appapi`` with the on-device ``nights`` directory as the root.

Called from Java as::

    Python.getInstance().getModule("app_local")
        .callAttr("handle", rootDir, method, target, contentType, body)
        .toString()

Returns a JSON string ``{"status": <http code>, "body": <json object>}`` so the
Java side does not need to parse Python exceptions separately.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from sleepaudio import appapi

MAX_BODY = 8192


def _resp(status: int, body: Any) -> str:
    return json.dumps({"status": status, "body": body}, ensure_ascii=False)


def _night_for(root: Path, sid: str):
    session = appapi._session_from_path(root, sid)
    if session is None:
        return None, None
    found = appapi._sessions(root)
    no = next((i + 1 for i, p in enumerate(found) if p.name == session.name), 1)
    return session, appapi.build_night(session, no)


def handle(root_dir: str, method: str, target: str, ctype: str = "", body: str = "") -> str:
    """Route one /api request. Never raises: errors become a JSON response."""
    root = Path(root_dir)
    method = (method or "GET").upper()
    parsed = urlsplit(target or "")
    path = parsed.path
    parts = [p for p in path.split("/") if p]
    ctype = (ctype or "").split(";")[0].strip().lower()
    try:
        if path == "/api/ping":
            return _resp(200, {
                "ok": True, "app": "good_sleep", "source": "device",
                "nights": len(appapi._sessions(root)),
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            })

        if path == "/api/nights" and method == "GET":
            raw = parse_qs(parsed.query).get("limit", [str(appapi.MAX_NIGHTS)])[0]
            try:
                limit = max(1, min(appapi.MAX_NIGHTS, int(raw)))
            except ValueError:
                limit = appapi.MAX_NIGHTS
            nights = appapi.build_nights(root, limit)
            return _resp(200, {
                "ok": True, "nights": nights,
                "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            })

        if len(parts) == 3 and parts[:2] == ["api", "nights"] and method == "GET":
            session, night = _night_for(root, parts[2])
            if session is None:
                return _resp(404, {"ok": False, "error": "night not found"})
            if night is None:
                return _resp(404, {"ok": False, "error": "night not readable"})
            return _resp(200, {"ok": True, "night": night})

        is_labels = len(parts) == 4 and parts[:2] == ["api", "nights"] and parts[3] == "labels"
        if is_labels:
            session = appapi._session_from_path(root, parts[2])
            if session is None:
                return _resp(404, {"ok": False, "error": "night not found"})
            if method == "GET":
                return _resp(200, {"ok": True, "labels": appapi.read_labels(session)})
            if method == "DELETE":
                status, payload = appapi.apply_label(session, {"reset": True})
                return _resp(status, payload)
            if method == "POST":
                if ctype != "application/json":
                    return _resp(415, {"ok": False, "error": "application/json required"})
                if not body or len(body.encode("utf-8")) > MAX_BODY:
                    return _resp(400, {"ok": False, "error": "invalid body size"})
                try:
                    payload = json.loads(body)
                except ValueError:
                    return _resp(400, {"ok": False, "error": "invalid json"})
                if not isinstance(payload, dict):
                    return _resp(400, {"ok": False, "error": "object expected"})
                try:
                    status, out = appapi.apply_label(session, payload)
                except OSError as exc:
                    return _resp(500, {"ok": False, "error": f"write failed: {exc}"})
                return _resp(status, out)
            return _resp(405, {"ok": False, "error": "method not allowed"})

        return _resp(404, {"ok": False, "error": "unknown api"})
    except Exception as exc:  # never let an API bug take the server down
        return _resp(500, {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"})
