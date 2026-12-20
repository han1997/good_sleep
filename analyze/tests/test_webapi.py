"""Tests for the NAS analysis-job API (webapi.py; the web page does not record).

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

    def test_status_shape_and_recording_removed(self) -> None:
        status, data = self._req("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("job", data)
        self.assertIn("pending", data)
        self.assertNotIn("recording", data)
        self.assertNotIn("tls_port", data["info"])
        self.assertEqual(data["info"]["version"], webapi.APP_VERSION)
        self.assertEqual(self._req("GET", "/api/info")[0], 200)
        # The web page no longer records: every /api/record/* route is gone.
        for path, body in (("/api/record/start", {}), ("/api/record/stop", {"session": "x"}),
                           ("/api/record/abort", {"session": "x"})):
            self.assertEqual(self._req("POST", path, body)[0], 404)
            self.assertFalse((self.tmp / "session-x").exists())
        self.assertEqual(self._req("POST", "/api/record/chunk?session=session-x", b"\x00\x00",
                                   "application/octet-stream")[0], 404)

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
