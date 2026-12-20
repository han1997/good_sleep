"""Tests for the NAS web recorder / analysis-job API (webapi.py).

Run from the repository root:
    PYTHONPATH=analyze python -m unittest discover -s analyze/tests -v
"""
from __future__ import annotations

import functools
import json
import math
import shutil
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from sleepaudio import appapi, watch, webapi

REPO = Path(__file__).resolve().parents[2]
SAMPLE = REPO / "analyze" / "sample-report"
SAMPLE_SID = "session-20261210-225100"


def _pcm(seconds: float, freq: float = 210.0, amp: float = 0.05) -> bytes:
    """16 kHz mono PCM16 little-endian sine."""
    n = int(seconds * 16000)
    out = bytearray(n * 2)
    for i in range(n):
        v = int(32767 * amp * math.sin(2 * math.pi * freq * i / 16000.0))
        struct.pack_into("<h", out, i * 2, v)
    return bytes(out)


def _wav(path: Path, data: bytes) -> None:
    import wave
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(data)


def _wait_job(base: str, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = _get_json(base, "/api/status")
        job = last.get("job") or {}
        if job.get("state") in ("done", "error"):
            return job
        time.sleep(0.15)
    raise AssertionError("analysis job did not finish: %r" % (last,))  # pragma: no cover


def _get_json(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=10) as resp:
        return json.loads(resp.read())


class WebApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="gs-webapi-"))

        class Quiet(watch._QuietHandler):
            def log_message(self, fmt, *args):  # noqa: D401 - silence test output
                return

        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        functools.partial(Quiet, directory=str(cls.tmp)))
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        # Never leave an active fake recording that would break the next class.
        for st in list(webapi._ACTIVE.values()):
            webapi._finalize(st)
            shutil.rmtree(st["path"], ignore_errors=True)
        webapi._QUEUE.clear()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=3)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _req(self, method: str, path: str, body=None, ctype: str = "application/json"):
        data = None
        headers = {}
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_status_shape_and_unknown_routes(self) -> None:
        status, data = self._req("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("job", data)
        self.assertIn("pending", data)
        self.assertIn("recording", data)
        self.assertEqual(data["info"]["segmentSeconds"], webapi.SEGMENT_SECONDS)
        self.assertEqual(data["info"]["version"], webapi.APP_VERSION)
        self.assertEqual(self._req("GET", "/api/info")[0], 200)
        # Recording endpoints reject non-JSON / wrong sessions without touching disk.
        self.assertEqual(self._req("POST", "/api/record/start", b"x", "text/plain")[0], 415)
        self.assertEqual(self._req("POST", "/api/record/stop", {"session": "session-nope"})[0], 404)
        self.assertEqual(self._req("POST", "/api/record/abort", {"session": "session-nope"})[0], 404)

    def test_record_chunks_stop_analyze_end_to_end(self) -> None:
        status, data = self._req("POST", "/api/record/start", {})
        self.assertEqual(status, 200)
        sid = data["session"]
        self.assertTrue(sid.startswith("session-"))
        self.assertEqual(data["sampleRate"], 16000)

        chunk = _pcm(1.0)
        total = 0.0
        for i in range(3):
            st, res = self._req("POST", "/api/record/chunk?session=" + sid, chunk,
                                "application/octet-stream")
            self.assertEqual(st, 200)
            total = res["seconds"]
            self.assertEqual(res["part"], 1)
        self.assertAlmostEqual(total, 3.0, places=1)
        # While active, the session is reported as recording and hidden from pending.
        status, st_data = self._req("GET", "/api/status")
        self.assertTrue(any(r["session"] == sid for r in st_data["recording"]))
        self.assertFalse(any(r["session"] == sid for r in st_data["pending"]))
        # A chunk for a path-like session is rejected without touching anything.
        self.assertEqual(self._req("POST", "/api/record/chunk?session=../x", chunk,
                                   "application/octet-stream")[0], 404)

        status, data = self._req("POST", "/api/record/stop", {"session": sid})
        self.assertEqual(status, 200)
        # Further chunks are refused once stopped.
        self.assertEqual(self._req("POST", "/api/record/chunk?session=" + sid, chunk,
                                   "application/octet-stream")[0], 404)

        job = _wait_job(self.base)
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertEqual(job["session"], sid)
        self.assertAlmostEqual(job["result"]["duration_s"], 3.0, delta=0.3)
        self.assertIn("/report/report.html", job["result"]["report_url"])
        self.assertTrue((self.tmp / sid / "report" / "summary.json").is_file())
        meta = json.loads((self.tmp / sid / "meta.json").read_text(encoding="utf-8"))
        self.assertFalse(meta["partial"])
        self.assertEqual(meta["audio_source"], "browser-webaudio")

        nights = _get_json(self.base, "/api/nights?limit=50")["nights"]
        self.assertIn(sid, [n["id"] for n in nights])

    def test_abort_discards_only_active_recording(self) -> None:
        status, data = self._req("POST", "/api/record/start", {})
        sid = data["session"]
        self._req("POST", "/api/record/chunk?session=" + sid, _pcm(0.5), "application/octet-stream")
        status, res = self._req("POST", "/api/record/abort", {"session": sid})
        self.assertEqual(status, 200)
        self.assertTrue(res["aborted"])
        self.assertFalse((self.tmp / sid).exists())
        # A finished session (with a report) can never be aborted.
        session = self.tmp / SAMPLE_SID
        shutil.copytree(SAMPLE, session / "report")
        self.assertEqual(self._req("POST", "/api/record/abort", {"session": SAMPLE_SID})[0], 404)
        self.assertTrue((session / "report" / "summary.json").is_file())

    def test_pending_upload_analyzed_on_demand(self) -> None:
        sid = "session-pending-upload-1"
        d = self.tmp / sid
        d.mkdir()
        _wav(d / "part-000.wav", _pcm(2.0))
        status, data = self._req("GET", "/api/status")
        row = next(r for r in data["pending"] if r["session"] == sid)
        self.assertEqual(row["parts"], 1)
        self.assertAlmostEqual(row["seconds"], 2.0, delta=0.2)
        status, res = self._req("POST", "/api/analyze", {"session": sid})
        self.assertEqual(status, 200)
        job = _wait_job(self.base)
        self.assertEqual(job["state"], "done", job.get("error"))
        self.assertTrue((d / "report" / "summary.json").is_file())
        status, data = self._req("GET", "/api/status")
        self.assertFalse(any(r["session"] == sid for r in data["pending"]))
        # Nothing left to analyze -> 400.
        self.assertEqual(self._req("POST", "/api/analyze", {})[0], 400)
        # Report sessions cannot be re-analyzed through a bogus path.
        self.assertEqual(self._req("POST", "/api/analyze", {"session": "../etc"})[0], 400)

    def test_nights_limit_allows_full_history(self) -> None:
        made = []
        for i in range(14):
            d = self.tmp / ("session-hist-%02d" % i)
            if not d.exists():
                shutil.copytree(SAMPLE, d / "report")
                (d / "meta.json").write_text(
                    json.dumps({"start_epoch_ms": 1765030000000 + i * 86400000}),
                    encoding="utf-8")
            made.append(d.name)
        nights = _get_json(self.base, "/api/nights?limit=100")["nights"]
        for name in made:
            self.assertIn(name, [n["id"] for n in nights])
        # Default stays small so the phone API payload does not balloon.
        self.assertEqual(len(_get_json(self.base, "/api/nights")["nights"]), appapi.MAX_NIGHTS)
        self.assertLessEqual(len(_get_json(self.base, "/api/nights?limit=9999")["nights"]),
                             appapi.MAX_LIMIT)


if __name__ == "__main__":
    unittest.main()
