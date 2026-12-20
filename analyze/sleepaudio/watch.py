"""Watch a directory of sessions (e.g. a WebDAV folder on the NAS).

Every poll: pick up finished segments, merge them into the session state,
and regenerate the report. Nothing is deleted; the reader can rerun this.
"""
from __future__ import annotations

import functools
import html
import json
import math
import re
import sys
import threading
import time
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import numpy as np

from .audio import session_parts
from .config import Config
from .incremental import (
    add_part, build_result, load_state, save_state, session_meta, wav_complete,
)
from .listen import write_listen_page
from .report import write_outputs
from . import appapi, theme, view, webapi

SESSION_PREFIX = "session-"
AUDIO_RE = re.compile(r"/session-([^/]+)/listen/(part-\d+\.wav)")
GAIN_DEFAULT = 24.0
GAIN_MAX = 40.0
LISTEN_MARKER = "sleepaudio-listen-v3"


def analyze_session(session: Path, cfg: Config, force: bool = False) -> dict[str, Any]:
    state = load_state(session)
    added = 0
    for part in session_parts(session):
        if wav_complete(part) and add_part(state, part, cfg):
            added += 1
    if added:
        save_state(session, state)
    if not state.parts:
        return {"session": str(session), "added": 0, "skipped": "no complete segments"}

    meta = session_meta(session)
    result = build_result(state, cfg, label=session.name, session_meta=meta)
    result["analyzed_at"] = time.strftime("%Y-%m-%d %H:%M")
    out = session / "report"
    parts = session_parts(session)
    # write_outputs already persists report/summary.json, which holds every
    # field below; no second copy at the session root.
    write_outputs(result, parts, out, cfg, note="", listen=True)
    listen_path = out / "listen.html"
    current_listen = False
    if listen_path.exists():
        try:
            current_listen = LISTEN_MARKER in listen_path.read_text(
                encoding="utf-8", errors="ignore")[:4096]
        except OSError:
            pass
    if added or not current_listen:
        complete = [p for p in parts if wav_complete(p)]
        if complete:
            write_listen_page(session, complete, result, out)
    return {
        "session": str(session),
        "added": added,
        "duration_s": result["duration_s"],
        "gaps": result["suspected_gap_count"],
        "report": str(out / "report.html"),
    }


def prune(session: Path, keep_days: float, meta: dict[str, Any]) -> int:
    """Delete audio of finished sessions older than keep_days; keep the report."""
    if keep_days <= 0 or not meta or meta.get("partial", True):
        return 0
    started = meta.get("start_epoch_ms")
    if not started:
        return 0
    age_days = (time.time() - float(started) / 1000.0) / 86400.0
    if age_days < keep_days:
        return 0
    removed = 0
    for part in session_parts(session):
        try:
            part.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _data_chunk(path: Path, total: int) -> tuple[int, int] | None:
    """(offset, length) of the PCM payload in a RIFF/WAVE file."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return None
            pos = 12
            while pos + 8 <= total:
                fh.seek(pos)
                cid = fh.read(4)
                raw_size = fh.read(4)
                if len(raw_size) < 4:
                    break
                size = int.from_bytes(raw_size, "little")
                if cid == b"data":
                    off = pos + 8
                    return off, max(0, min(size, total - off))
                pos += 8 + size + (size & 1)
    except OSError:
        return None
    return None


class _QuietHandler(SimpleHTTPRequestHandler):
    """Reports, clips, and a gain-boosted listen stream; raw WAVs stay private."""

    def log_message(self, fmt: str, *args: Any) -> None:
        msg = fmt % args
        if "/listen/" in msg:
            return
        sys.stderr.write("%s - %s\n" % (self.address_string(), msg))

    def _audio_path(self, parsed) -> Path | None:
        match = AUDIO_RE.fullmatch(parsed.path)
        if not match:
            return None
        return Path(self.directory) / ("session-" + match.group(1)) / match.group(2)

    def _range_error(self, total: int) -> None:
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{total}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_audio(self, part: Path, parsed, head_only: bool) -> None:
        try:
            total = part.stat().st_size
        except OSError:
            self.send_error(404, "no such part")
            return
        if total <= 0:
            self._range_error(total)
            return

        raw_gain = parse_qs(parsed.query).get("gain", [str(GAIN_DEFAULT)])[0]
        try:
            gain = float(raw_gain)
        except ValueError:
            gain = GAIN_DEFAULT
        if not math.isfinite(gain):
            gain = GAIN_DEFAULT
        gain = min(GAIN_MAX, max(0.0, gain))

        pcm16 = False
        try:
            with wave.open(str(part), "rb") as wf:
                pcm16 = wf.getsampwidth() == 2 and wf.getnchannels() == 1
        except (OSError, EOFError, wave.Error):
            pass
        chunk = _data_chunk(part, total) if pcm16 else None
        factor = 10.0 ** (gain / 20.0) if chunk and gain > 0.01 else None

        status = 200
        start, end = 0, total - 1
        rng = (self.headers.get("Range") or "").strip()
        if rng:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng)
            if not m or (not m.group(1) and not m.group(2)):
                self._range_error(total)
                return
            a, b = m.group(1), m.group(2)
            if a:
                start = int(a)
                end = int(b) if b else total - 1
            else:
                start = max(0, total - int(b))
                end = total - 1
            if start >= total or end < start:
                self._range_error(total)
                return
            end = min(end, total - 1)
            status = 206

        if chunk:
            off = chunk[0]
            # Range cuts can split a 16-bit sample; nudge outward to keep pairs.
            if start >= off:
                start -= (start - off) & 1
            if end >= off and ((end - off) & 1) == 0:
                end -= 1
            if end < start:
                end = start

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        if head_only:
            return

        with open(part, "rb") as fh:
            fh.seek(start)
            offset = start
            remaining = length
            while remaining > 0:
                buf = fh.read(min(65536, remaining))
                if not buf:
                    break
                if factor is not None and chunk:
                    data_off, data_len = chunk
                    i0 = max(0, data_off - offset)
                    i1 = min(len(buf), data_off + data_len - offset)
                    if i1 > i0:
                        usable = (i1 - i0) & ~1
                        i1 = i0 + usable
                        if usable:
                            seg = np.frombuffer(buf[i0:i1], dtype="<i2")
                            loud = np.clip(seg.astype(np.int32) * factor,
                                           -32768, 32767).astype("<i2")
                            buf = buf[:i0] + loud.tobytes() + buf[i1:]
                try:
                    self.wfile.write(buf)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                offset += len(buf)
                remaining -= len(buf)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        # v2 App: static shell under /app/ and JSON API under /api/.
        if appapi.handle_get(self, parsed, Path(self.directory)):
            return
        if parsed.path in ("", "/"):
            self.send_response(302)
            self.send_header("Location", "/index.html")
            self.end_headers()
            return
        part = self._audio_path(parsed)
        if part is not None:
            if not part.is_file():
                self.send_error(404, "no such part")
                return
            self._serve_audio(part, parsed, head_only=False)
            return
        # Reports and their clips only: raw night audio stays behind WebDAV auth.
        if parsed.path != "/index.html" and "/report/" not in parsed.path:
            self.send_error(403, "only reports are served")
            return
        super().do_GET()

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path in ("", "/"):
            self.send_response(302)
            self.send_header("Location", "/index.html")
            self.end_headers()
            return
        part = self._audio_path(parsed)
        if part is not None:
            if not part.is_file():
                self.send_error(404, "no such part")
                return
            self._serve_audio(part, parsed, head_only=True)
            return
        if parsed.path != "/index.html" and "/report/" not in parsed.path:
            self.send_error(403, "only reports are served")
            return
        super().do_HEAD()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if appapi.handle_post(self, parsed, Path(self.directory)):
            return
        self.send_error(405, "method not allowed")

    def do_DELETE(self) -> None:
        self.do_POST()


def _write_index(root: Path, interval_s: float = 20.0) -> None:
    sessions_with_reports = [
        (session, session / "report" / "report.html")
        for session in sorted(sessions(root), reverse=True)
        if (session / "report" / "report.html").exists()
    ]
    rows = []
    latest = "—"
    total_bytes = 0
    for index, (session, report) in enumerate(sessions_with_reports):
        summary_path = report.parent / "summary.json"
        try:
            result = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            result = {}
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(report.stat().st_mtime))
        if index == 0:
            latest = stamp
        safe_name = html.escape(session.name)
        session_url = quote(session.name, safe="")
        night = html.escape(view.date_label(result) or session.name)
        duration = view.human(float(result.get("duration_s") or 0))
        segments = result.get("segments", len(session_parts(session)))
        snore = float(result.get("snore_pct") or 0.0)
        gaps = int(result.get("suspected_gap_count") or 0)
        episodes = result.get("episodes") or result.get("events") or []
        talk = sum(1 for e in episodes if e.get("kind") == "talk")
        floor = result.get("noise_floor_db")
        floor_text = f"{float(floor):.1f} dBFS" if floor is not None else "—"
        for part in session_parts(session):
            try:
                total_bytes += part.stat().st_size
            except OSError:
                pass
        listen = session / "report" / "listen.html"
        listen_link = (
            f'<a class="btn" href="{session_url}/report/listen.html">听整夜</a>'
            if listen.exists() else ""
        )
        badge = '<span class="badge live">最新</span>' if index == 0 else ""
        rows.append(
            f'<article class="night"><div class="night-main">'
            f'<p class="kicker">NIGHT {len(sessions_with_reports) - index:02d} · {safe_name}</p>'
            f'<h2><a href="{session_url}/report/report.html">{night}</a>{badge}</h2>'
            f'<p class="sub">{duration} · {segments} 段 · 分析于 {stamp}</p></div>'
            f'<div class="figures"><span>鼾声 <b>{snore:.1f}%</b></span>'
            f'<span>候选间隙 <b>{gaps}</b></span><span>梦话段 <b>{talk}</b></span>'
            f'<span>底噪 <b>{floor_text}</b></span></div>'
            f'<div class="actions"><a class="btn" href="{session_url}/report/report.html">看报告</a>'
            f'{listen_link}</div></article>'
        )
    nights = "".join(rows) or '<p class="empty">尚无已分析夜间记录。录音开始后，分段会自动出现在这里。</p>'
    used_gb = total_bytes / (1024 ** 3)
    body = f"""
    <main><header class="head"><div><p class="kicker">SLEEPAUDIO / NAS</p><h1>夜间记录</h1>
      <p>每晚一行。报告提供时间线与回听入口；整夜回放按录音分段推流，原始 WAV 仍由 WebDAV 管理。手机端核验与跳过安静回放请开 App。</p></div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><a class="btn btn--primary" href="/app/">打开 App</a>{theme.THEME_BTN}</div></header>
      <section class="service" aria-label="服务状态"><div><span class="dot ok"></span><span>本地服务</span></div>
        <span>轮询 <b>{interval_s:g} 秒</b></span><span>最近分析 <b>{latest}</b></span>
        <span>已分析 <b>{len(sessions_with_reports)}</b> 夜</span><span>录音占用 <b>{used_gb:.2f} GB</b></span></section>
      <section class="nights" aria-label="夜间记录列表">{nights}</section>
      <p class="note">报告端口仅提供 report/ 下的报告与片段、listen/ 的回放流；裸分段 WAV 与 meta.json 不通过此服务暴露。原始录音请走 WebDAV。</p>
      <footer class="foot"><span>good_sleep · 本地分析 · 无云端上传</span><span>报告每 20 秒更新</span></footer>
    </main>
    """
    css = """
    main{max-width:1120px;margin:auto;padding:38px 28px 80px}.head{display:flex;justify-content:space-between;align-items:end;gap:20px;margin-bottom:26px}.head>div>p:last-child{color:var(--muted);font-size:13px;margin-top:9px;max-width:720px}
    .service{display:flex;align-items:center;gap:22px;flex-wrap:wrap;padding:13px 16px;border:1px solid var(--line);background:var(--surface);color:var(--muted);font-size:11px}
    .service div{display:flex;align-items:center;gap:7px;color:var(--fg-2)}.service b{color:var(--fg-2);font:11px var(--font-mono);margin-left:4px}
    .nights{margin-top:20px;border-top:1px solid var(--line)}.night{display:grid;grid-template-columns:minmax(220px,1.2fr) minmax(300px,1fr) auto;gap:22px;align-items:center;padding:20px 14px;border-bottom:1px solid var(--line)}
    .night h2{margin-top:4px;font-size:19px}.night h2 a{text-decoration:none}.night h2 a:hover{color:var(--accent)}.night .sub{margin-top:6px;font-size:11px}
    .figures{display:grid;grid-template-columns:repeat(2,minmax(92px,1fr));gap:7px 20px;color:var(--muted);font-size:11px}.figures b{display:block;margin-top:3px;color:var(--fg-2);font:12px var(--font-mono)}
    .badge{display:inline-block;margin-left:9px;padding:2px 7px;border:1px solid var(--line-2);border-radius:20px;color:var(--muted);font-size:9px;vertical-align:middle}.badge.live{border-color:var(--accent);color:var(--accent)}
    .actions{display:flex;gap:6px}.btn{height:34px;padding:0 11px;font-size:11px}.empty{padding:30px 14px;color:var(--muted);font-size:13px}.note{margin-top:20px;color:var(--muted);font-size:11.5px;line-height:1.7;max-width:900px}
    @media(max-width:780px){main{padding:24px 15px 60px}.head{align-items:flex-start}.night{grid-template-columns:1fr auto;gap:12px;padding:17px 3px}.figures{grid-column:1/-1;grid-row:2;display:flex;flex-wrap:wrap;gap:8px 18px}.figures span{min-width:80px}.figures b{display:inline;margin-left:3px}.actions{grid-column:2;grid-row:1}.service{gap:12px}.night h2{font-size:17px}}
    @media(max-width:440px){.actions{flex-direction:column;align-items:stretch}.actions .btn{height:30px}.service{font-size:10px}}
    """
    (root / "index.html").write_text(
        theme.page("夜间记录 · good_sleep", css, body,
                   description="本地夜间声音分析报告与整夜回放入口"),
        encoding="utf-8",
    )


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        # A phone that scrolls away mid-clip is normal, not an error worth a traceback.
        import sys as _sys
        exc = _sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        import ssl as _ssl
        if isinstance(exc, _ssl.SSLError):
            return  # e.g. plain HTTP sent to the HTTPS port, or a rejected self-signed cert
        super().handle_error(request, client_address)


def _make_server(root: Path, port: int) -> _Server:
    handler = functools.partial(_QuietHandler, directory=str(root))
    return _Server(("0.0.0.0", port), handler)


def serve(root: Path, port: int, tls_port: int = 0,
          tls_cert: str = "", tls_key: str = "") -> None:
    """Serve reports/App over HTTP; optionally HTTPS too (browser mic needs it)."""
    httpd = _make_server(root, port)
    print(f"serving reports on http://0.0.0.0:{port}", flush=True)
    if tls_port and tls_cert and tls_key and Path(tls_cert).is_file() and Path(tls_key).is_file():
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=tls_cert, keyfile=tls_key)
        https = _make_server(root, tls_port)
        https.socket = ctx.wrap_socket(https.socket, server_side=True)
        webapi.set_tls_port(tls_port)
        threading.Thread(target=https.serve_forever, daemon=True, name="https").start()
        print(f"serving App on https://0.0.0.0:{tls_port} (self-signed; for browser recording)",
              flush=True)
    else:
        webapi.set_tls_port(None)
    httpd.serve_forever()


def sessions(root: Path) -> list[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith(SESSION_PREFIX))


def watch(root: str | Path, cfg: Config, interval_s: float = 20.0,
          once: bool = False, keep_days: float = 0.0,
          serve_port: int = 0, tls_port: int = 0,
          tls_cert: str = "", tls_key: str = "") -> None:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    webapi.configure(cfg, root)
    print(f"watching {root} every {interval_s:.0f}s", flush=True)
    if serve_port:
        threading.Thread(target=serve,
                         args=(root, serve_port, tls_port, tls_cert, tls_key),
                         daemon=True).start()
    while True:
        webapi.reap_stale(root)
        for session in sessions(root):
            if webapi.is_recording(session.name):
                continue  # browser is still streaming into this session
            try:
                with webapi.ANALYZE_LOCK:
                    info = analyze_session(session, cfg)
            except Exception as e:  # keep watching: one bad file must not stop the night
                print(f"error {session.name}: {e.__class__.__name__}: {e}",
                      file=sys.stderr, flush=True)
                continue
            removed = prune(session, keep_days, session_meta(session))
            if removed:
                info["pruned"] = removed
            if info.get("added") or removed:
                print(json.dumps(info, ensure_ascii=False), flush=True)
        _write_index(root, interval_s)
        if once:
            return
        time.sleep(interval_s)
